"""Negative controls run against artifacts and subprocesses from this build."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from copy import deepcopy
from typing import Any, Callable

from recorder import CHANNEL, TARGET, Registrar, utc

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent


def must(ok: bool, why: str) -> None:
    if not ok:
        raise RuntimeError(why)


def check_controls(run: Path, node: str, open_process: Callable[..., Any]) -> list[str]:
    from client_a import read, rules

    done: list[str] = []
    work = run/"controls"
    work.mkdir()
    original = run/"race"/"A"
    seed, final, profile = (read(original/n) for n in ("record.json","returned.json","profile.json"))
    for name in ("record.json","profile.json"):
        shutil.copyfile(original/name, work/name)
    retained_head=read(run/"race"/"result.json")["record_head"]
    variants={}
    changed=deepcopy(final)
    changed["chain"][0]["body"]["canonical_params"]["sample_rate_hz"]+=1
    variants["changed_intent"]=changed
    changed=deepcopy(final)
    changed["chain"][1],changed["chain"][2]=changed["chain"][2],changed["chain"][1]
    variants["reordered_entries"]=changed
    variants["truncated_at_retained_head"]={**final,"chain":final["chain"][:3]}
    changed={**final,"chain":deepcopy(final["chain"][:2])}
    last=changed["chain"][-1]
    sig=last["body"]["response"]["signature"]
    last["body"]["response"]["signature"]=("A" if sig[0]!="A" else "B")+sig[1:]
    last["entry_hash"]=rules.digest({k:v for k,v in last.items() if k!="entry_hash"})
    variants["altered_signature_rehashed_chain"]=changed
    for name, packet in variants.items():
        (work/"returned.json").write_text(json.dumps(packet),encoding="utf-8")
        argv=[sys.executable,"-B",str(ROOT/"client_a.py"),"audit"]
        if name=="truncated_at_retained_head":
            argv+=["--head",retained_head]
        result=subprocess.run(argv,cwd=work,capture_output=True,timeout=10)
        must(result.returncode!=0 and (b"ValueError" in result.stderr or b"InvalidSignature" in result.stderr),
             "unexpected archive outcome: "+name)
        done.append(name)
    for name in ("stale_receipt","concurrent_writer","cut_before_replace"):
        cwd=work/name
        cwd.mkdir()
        for file in ("record.json","profile.json"):
            shutil.copyfile(original/file,cwd/file)
        config={"FR_CLOCK":utc(28800000-93),"FR_READ":"local-test-read","FR_OBJECTIVE":"observe"}
        if name=="cut_before_replace":
            config["FR_TEST_CUT_AFTER_FSYNC"]="1"
        with open_process([node,str(ROOT/"client_b.mts")],cwd,config) as (proc,outgoing):
            first=outgoing()
            must(first["request"]["method"]=="read_channel","expected first read")
            if name=="concurrent_writer":
                other={**final,"chain":final["chain"][:3]}
                tmp=cwd/"other.tmp"
                tmp.write_text(json.dumps(other),encoding="utf-8")
                os.replace(tmp,cwd/"record.json")
            response=final["chain"][1]["body"]["response"] if name=="stale_receipt" else {"status":"busy"}
            proc.stdin.write(json.dumps({"response":response,"received_at":utc(28800000-88)})+"\n")
            proc.stdin.flush()
            must(outgoing() is None,"unexpected subsequent request: "+name)
            code=proc.wait(timeout=10)
        if name=="stale_receipt":
            must(code!=0 and "unbound response" in (cwd/"stderr.txt").read_text() and read(cwd/"record.json")==seed,
                 "reused signed reply accepted")
        elif name=="concurrent_writer":
            branches=list(cwd.glob("branch-*.json"))
            must(code!=0 and len(branches)==1 and read(cwd/"record.json")==other and
                 read(branches[0])["chain"][-1]["type"]=="EVIDENCE","lost conflicting branch")
        else:
            must(code==86 and read(cwd/"record.json")==seed,"torn visible journal")
        done.append(name)

    dev=Registrar("L2")
    req=final["chain"][4]["body"]["request"]
    params=seed["chain"][0]["body"]["canonical_params"]
    s=dev.start(CHANNEL,req["operation_id"],"owner-A",req["intent_hash"],params)
    try:
        dev.dispatch("B",dev.tokens["read"],req)
    except PermissionError:
        must(dev.current[CHANNEL] is s and s.status=="active","read credential changed session")
    else:
        raise RuntimeError("read credential authorized cancellation")
    done.append("read_credential_denied_at_registrar")
    encoding=ROOT/"encoding-vectors.json"
    for v in json.loads(encoding.read_text(encoding="utf-8")):
        must(rules.digest(json.loads(v["json"]))==v["hash"],"Python canonical bytes")
    subprocess.run([node,str(ROOT/"client_b.mts"),"--check-encoding",str(encoding)],check=True,timeout=10)
    done.append("cross_language_unicode_key_order_and_changed_parameter")
    for script in ("check_examples.py","test_rules.py"):
        subprocess.run([sys.executable,"-B",str(REPO/"spec/examples"/script)],capture_output=True,check=True,timeout=20)
        done.append(script)
    return done
