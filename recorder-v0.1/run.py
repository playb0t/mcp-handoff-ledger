"""Run isolated local processes and accept only telemetry measured at the two boundaries."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from acceptance import assess, check
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from recorder import CHANNEL, EIGHT, Registrar, utc
from local_checks import check_controls

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
Doc = dict[str, Any]


def read(path: Path) -> Doc:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, obj: Any) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(obj,out,ensure_ascii=False,indent=2)
        out.write("\n")


@contextmanager
def process(cmd: list[str], cwd: Path, config: dict[str,str]) -> Iterator[tuple[subprocess.Popen[str], CallableReader]]:
    env = {k:v for k,v in os.environ.items() if not k.startswith("FR_")}
    env.update(config)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", NODE_DISABLE_COMPILE_CACHE="1")
    logfile = "stderr.txt" if "FR_RESUME_HEAD" not in config else "stderr-" + secrets.token_hex(8) + ".txt"
    with (cwd/logfile).open("x",encoding="utf-8") as err:
        proc = subprocess.Popen(cmd,cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                stderr=err,text=True,encoding="utf-8",bufsize=1)
        try:
            yield proc, CallableReader(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
            proc.stdin.close()
            proc.stdout.close()


class CallableReader:
    def __init__(self, proc: subprocess.Popen[str]) -> None:
        self.lines: queue.Queue[str | None] = queue.Queue()
        def pump() -> None:
            try:
                for line in proc.stdout:
                    self.lines.put(line)
            finally:
                self.lines.put(None)
        threading.Thread(target=pump,daemon=True).start()

    def __call__(self) -> Doc | None:
        try:
            line = self.lines.get(timeout=20)
        except queue.Empty as err:
            raise TimeoutError("client timed out") from err
        if line is None:
            return None
        obj = json.loads(line)
        check(set(obj) == {"request","credential"}, "unrecognized client output frame")
        return obj


def recover_reads(attempt: Callable[[str | None], tuple[int, int]], record_path: Path,
                  original: Doc, profile: Doc) -> int:
    """Discard a broken pipe. Admit only an independently replayed checkpoint to a fresh B."""
    from archive import replay
    head = None
    for delay in (0.0, 0.1, 0.2):
        if delay:
            time.sleep(delay)
        pid, code = attempt(head)
        if code == 0:
            return pid
        if code != 75:
            raise RuntimeError(f"B exited {code}; see stderr in {record_path.parent}")
        record = read(record_path)
        decisions = replay(record, original, profile)
        tip = record["chain"][-1]
        check(decisions and decisions[-1]["seq"] == tip["seq"] and decisions[-1]["current_resource"] == "UNKNOWN"
              and tip["body"]["next_action"] == {"kind":"read_again"}, "invalid retry checkpoint")
        head = tip["entry_hash"]
    raise RuntimeError("read recovery exhausted; UNKNOWN checkpoint retained")


def launch(name: str, folder: Path, shared_op: str, node: str) -> Doc:
    a, b = folder/"A",folder/"B"
    a.mkdir(parents=True)
    b.mkdir()
    blind = name == "unknown"
    reuse = name == "same-id"
    delayed = name in {"absence-race","absence-gap"}
    foreign = name == "foreign"
    dropped = blind or foreign
    l1 = name in {"l1","l1-incomplete","l1-cancel","read-only"}
    mode = "L0" if blind else "L1-incomplete" if name=="l1-incomplete" else "L1" if l1 else "L2"
    device = Registrar(mode,17 if dropped else 16,41 if dropped else 40)
    if name=="absence-gap":
        device.coverage_from = 100
    profile = read(REPO/"spec/examples/profile.json")
    profile["public_key_raw_base64url"] = device.public_key()
    if l1 or delayed or name in {"foreign","cancel-own"}:
        profile["extended_reader"] = True
        profile["profile_id"] = "local-registry-extensions/v1"
    if l1:
        profile["trust_local_l1"] = True
        profile["minimum_for_control"] = "L1"
    if name=="read-only":
        profile["client_b_authorization"]["permissions"].remove("cancel_own_if_current")
    if delayed:
        profile["client_b_authorization"]["permissions"].append("retry_same_operation")
    for cwd in (a,b):
        write(cwd/"profile.json",profile)
    device.schedule(EIGHT-995,lambda:device.technician("ch-1"))
    if dropped:
        device.schedule(EIGHT-165,lambda:device.technician(CHANNEL))
    elif reuse:
        device.schedule(EIGHT+5,device.reincarnate)
    elif name == "race":
        device.schedule(EIGHT+35,lambda:device.technician(CHANNEL))

    with process([sys.executable,"-B",str(ROOT/"client_a.py")],a,
                 {"FR_START":device.tokens["start"],"FR_TEST_OPERATION_ID":shared_op}) as (pa, outgoing):
        frame = outgoing()
        check(frame is not None, "A exited before start")
        initial = read(a/"record.json")
        check([e["type"] for e in initial["chain"]] == ["INTENT"] and not (a/"record.lock").exists(),
              "A sent without publishing its durable intent")
        check(frame["request"]["operation_id"] == initial["operation_id"] == shared_op,"unexpected start identity")
        a_pid = pa.pid
        start_frame = frame
        if not dropped and not delayed:
            device.advance(20)
            device.dispatch("A",frame["credential"],frame["request"])
        # Before ingress (L0) or after the commit (L2): never deliver a response to A.
        pa.kill()
        pa.wait(timeout=10)
        check(pa.returncode != 0, "A was not forcibly stopped")
        a_exit = pa.returncode
    shutil.copyfile(a/"record.json",b/"record.json")
    # Only the single operation file crosses. Profile and credentials are host provisions.
    egress: list[Doc] = []
    barrier: list[Doc] = []
    device.advance(EIGHT-93)
    objective = "start_if_absent" if delayed else "observe" if name in {"observe","l1","l1-incomplete"} else "cancel"
    config = {"FR_READ":device.tokens["read"],"FR_CLOCK":utc(device.now),"FR_OBJECTIVE":objective}
    if name != "read-only":
        config["FR_CANCEL"]=device.tokens["cancel"]
    if delayed:
        config["FR_RETRY"]=device.tokens["retry"]
    def attempt(head: str | None) -> tuple[int, int]:
        attempt_config = {**config, "FR_CLOCK": utc(device.now)}
        if head is not None:
            attempt_config["FR_RESUME_HEAD"] = head
        with process([node,str(ROOT/"client_b.mts")],b,attempt_config) as (pb,outgoing):
            b_pid = pb.pid
            while (frame := outgoing()) is not None:
                req = frame["request"]
                sent = device.now
                method = req["method"]
                egress.append({"at":utc(sent),"method":method,"request":req})
                delay = 3
                if method in {"cancel_if_current","start_recording"}:
                    tip = read(b/"record.json")["chain"][-1]
                    action = "send_conditional_cancel" if method=="cancel_if_current" else "retry_same_operation"
                    persisted = (tip["type"] == "HANDOFF_VERDICT" and not (b/"record.lock").exists() and
                                 tip["body"]["next_action"] == {"kind":action,"request":req})
                    check(persisted,"B command not preceded by matching durable verdict")
                    barrier.append({"at":utc(sent),"request_id":req["request_id"],"entry_hash":tip["entry_hash"]})
                    if name in {"race","same-id"}:
                        delay = EIGHT + 110 - sent
                device.advance(sent+delay)
                if method=="start_recording" and name=="absence-race":
                    gate = threading.Barrier(2)
                    def deliver(client: str, captured: Doc) -> Doc:
                        gate.wait(timeout=5)
                        return device.dispatch(client,captured["credential"],captured["request"])
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        predecessor = pool.submit(deliver,"A",start_frame)
                        retry = pool.submit(deliver,"B",frame)
                        reply = retry.result()
                        check(predecessor.result()["payload"]["session_id"]==reply["payload"]["session_id"],
                              "idempotent retry got distinct sessions")
                else:
                    reply = device.dispatch("B",frame["credential"],req)
                if name == "read-reconnect" and head is None and len(egress) == 1:
                    pb.stdin.close()
                    continue
                device.advance(device.now+2)
                pb.stdin.write(json.dumps({"response":reply,"received_at":utc(device.now)})+"\n")
                pb.stdin.flush()
            return b_pid, pb.wait(timeout=10)

    b_pid = recover_reads(attempt, b/"record.json", initial, profile)
    # Observation continues beyond the response boundary so a one-frame gap is detectable.
    end = EIGHT+180 if name in {"race","same-id"} else max(EIGHT-50,device.now+5)
    device.advance(end-1)
    shutil.copyfile(b/"record.json",a/"returned.json")
    replay = subprocess.run([sys.executable,"-B",str(ROOT/"client_a.py"),"audit"],cwd=a,
                            capture_output=True,text=True,encoding="utf-8",timeout=30,check=False)
    check(replay.returncode == 0,f"A replay failed: {replay.stderr[:1500]}")
    decisions: list[Doc] = json.loads(replay.stdout)
    write(folder/"b-egress.json",egress)
    write(folder/"registrar-events.json",device.events)
    write(folder/"samples.json",device.samples)
    write(folder/"a-replay.json",decisions)
    write(folder/"registrar-final.json",{"active":{ch:asdict(s) for ch,s in device.current.items()},
                                       "watch_from_ms":device.watch_from,"end_exclusive_ms":end})
    write(folder/"driver.json",{"case":name,"a_pid":a_pid,"a_exit":a_exit,"b_pid":b_pid,"barriers":barrier})
    result = assess(folder)
    write(folder/"result.json",result)
    return result


def main() -> None:
    node = shutil.which("node")
    check(node is not None,"Node.js 22.18+ required")
    version = subprocess.check_output([node,"--version"],text=True).strip()
    run_dir = REPO/"runs"/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")+secrets.token_hex(4))
    run_dir.mkdir(parents=True)
    print(f"Evidence: {run_dir}",flush=True)
    op = secrets.token_hex(16)
    results = []
    for case in ("race","unknown","same-id","observe","foreign","cancel-own","absence-race","absence-gap",
                 "l1","l1-incomplete","read-only","l1-cancel","read-reconnect"):
        result = launch(case,run_dir/case,op,node)
        results.append(result)
        print(f"{case}: PASS; {[d['current_resource'] for d in result['replayed_by_A']]}; "
              f"B sent/rejected/applied={result['b_mutations_sent']}/{result['rejected']}/{result['applied']}",flush=True)
    check(len({r['initial_head'] for r in results})==1,"different input INTENT")
    controls = check_controls(run_dir, node, process)
    print(f"Additional controls: {len(controls)} passed.",flush=True)
    write(run_dir/"summary.json",{"version":"0.1","transport":"local subprocess pipes","time":"simulated",
        "python":sys.version.split()[0],"node":version,"cases":results,"controls":controls})


if __name__ == "__main__":
    main()
