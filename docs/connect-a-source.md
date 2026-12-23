# Connect a source

Your system keeps a record that shows whether something happened. You want that record in a case, signed, so that the next person does not need access to the system. This page takes a job log from an empty folder to a reviewed case.

Asking an observer needs the MCP extra:

```sh
python -m pip install "mcp-handoff-ledger[mcp] @ https://github.com/playb0t/mcp-handoff-ledger/releases/download/v0.7.0/mcp_handoff_ledger-0.7.0-py3-none-any.whl"
```

## 1. Make three decisions

These belong to somebody on the source's side, before the first receipt exists.

| Decision | The question | A bad answer |
| --- | --- | --- |
| The record | Which record, in which system, shows that this effect occurred for this subject? | "The call returned 200." That is what the caller saw, not a record of the effect. |
| The signer | Who can read that record and may speak for it? | The process that asked for the work signs for the system that did it, and the plan says `independent`. |
| The route of the digest | How does the recipient learn the plan digest without taking it from the file or from the sender? | One person writes the plan, sends the file and reads out the digest. |

In this example the record is a line in the job log, the signer is a reader on the machine that runs the jobs, and the digest goes into the team's repository.

## 2. Have something to read

Save this as `jobs.jsonl`:

```json
{"job": "report-0412", "step": "build", "status": "done"}
{"job": "report-0412", "step": "upload", "status": "done"}
{"job": "report-0413", "step": "build", "status": "done"}
```

## 3. Create the observer's key

```sh
handoff-ledger keygen --out observer.pem
```

The command writes the private key to `observer.pem` and prints the public key. Keep the file where only the observer can read it: it is not encrypted.

## 4. Write the plan

Save this as `plan.json`, with the public key you just printed in place of `OBSERVER_PUBLIC_KEY`:

```json
{
  "id": "report-0412",
  "title": "Build the report and upload it",
  "steward": "reports-team",
  "rules": "flight-record/rules-2",
  "effects": [
    {"id": "upload", "title": "The report was uploaded", "profile": "job-log/1",
     "subject": {"job": "report-0412"}}
  ],
  "profiles": {
    "job-log/1": {
      "observers": {"log-reader": "OBSERVER_PUBLIC_KEY"},
      "witness": "actor",
      "outcomes": {"done": "confirmed", "absent": "unknown"},
      "resources": null,
      "fresh_for_ms": null
    }
  }
}
```

[Write a plan](write-a-plan.md) explains every choice in it.

## 5. Start the case

```sh
handoff-ledger init plan.json --out initial.json
```

```text
{"anchor": "sha256:…", "snapshot": "sha256:…"}
```

`anchor` is the plan digest. Use it wherever these pages say `PLAN_DIGEST`, and give it to the recipient now, before there is anything to argue about.

## 6. Write the reader

A reader is any program that takes the subject of the effect as JSON on standard input and prints one JSON object. Only `outcome` is required. Save this as `read_log.py`:

```python
# read_log.py: says whether the job log holds a finished upload for the subject's job
import json, sys
subject = json.load(sys.stdin)
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
hits = [r for r in rows if r["job"] == subject["job"] and r["step"] == "upload" and r["status"] == "done"]
print(json.dumps({"outcome": "done" if hits else "absent", "facts": {"matching_lines": str(len(hits))}}))
```

Run it by hand first. Most problems show up here, where you can see them. Save this as `subject.json`:

```json
{"job": "report-0412"}
```

```sh
cat subject.json | python read_log.py jobs.jsonl
```

```text
{"outcome": "done", "facts": {"matching_lines": "1"}}
```

In the Windows command prompt, write `type` instead of `cat`.

The reader may also print `resource`, `outcome_at`, `resource_at` and [`history_coverage`](rule-out-an-event.md). A missing time is the moment the reader returned. `facts` travel in the case in clear text, so print only what the recipient may see. A review does not show them: they are in the file, under `receipts[].body.facts`.

## 7. Ask it

`collect` starts the observer, asks for one reading and writes a new case. Everything after the first `--` is the observer's own command line; everything after the second one is your reader.

```sh
handoff-ledger collect --bundle initial.json --anchor PLAN_DIGEST --effect upload --out collected.json -- handoff-ledger provider initial.json --anchor PLAN_DIGEST --effect upload --kind command --observer log-reader --key observer.pem -- python read_log.py jobs.jsonl
```

Lines that begin with `Processing request of type` come from the MCP library and mean nothing here. Output files are never overwritten, so give each version of the case its own name.

**In a virtual environment on Windows**, `python` after the second `--` can start the system's Python instead of the one you tested with, and packages from your environment are then missing. Write the full path there, such as `C:/work/.venv/Scripts/python.exe`.

## 8. Review it

```sh
handoff-ledger review collected.json --anchor PLAN_DIGEST
```

```text
report-0412  effects_confirmed  |  Build the report and upload it
Steward: reports-team    As of: …
  upload  confirmed  |  resource: not_applicable  |  The report was uploaded  |  witness: actor
  upload  its witness cannot report: repeated, ruled_out
Receipts: unnumbered
Snapshot: … (independent pin: False)
```

Send `collected.json` to the recipient. They continue with [Receive a case](receive-a-case.md).

## When it does not work

The last line says why, and what your reader printed to standard error stands above it.

| You see | What happened |
| --- | --- |
| a `handoff-ledger:` line, and `provider failed: Connection closed` below it | The observer refused to start. The upper line names the key, the profile or the state file. |
| `provider returned an error: …` with `the reader command …` | The reader exited with an error, printed anything but one JSON object or ran longer than 30 seconds. |
| `provider returned an error: …` with another reason | The reader's answer does not fit the plan: a code that the profile does not map, or a number where text belongs. |
| the system's own message about a missing file | The program after the first `--` was not found. |

Run the reader by hand, as in step 6. If it works there, check which Python `collect` starts. Without a collector, a failed `collect` writes no file. A failed reading never turns into a negative answer.

## Other ways to sign

- **Git and SQLite.** `--kind git` and `--kind sqlite` read a branch and a `releases` table laid out as in the release example. Their profiles are fixed; see [Commands](reference/commands.md#provider).
- **Without MCP.** `handoff-ledger attest` signs an observation you wrote to a file. It needs no extra and shows the reason when a reading cannot be signed.
- **Your own server.** Any MCP stdio server with a tool named `observe_effect` that returns a signed receipt as structured output can stand after the `--` of `collect`.

## What this setup does not show

`collect` started the observer itself, so one machine and one person ran both sides. The signature shows which key reported. It does not show that the key was in other hands. And nothing in this case would reveal a request that went unanswered. [Number the receipts](number-receipts.md) addresses the second point, once the collector is a separate party.
