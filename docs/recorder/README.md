# Recorder v0.1

The first version of this project recorded a single operation: one client starts a recording through a registrar, loses the response, and a second client takes over. Its journal keeps what the second client knew at each decision. New work uses [cases](../concepts.md). This page is for journals that already exist and for the experiment itself.

Everything here runs from a checkout of the repository, with Python 3.11 or later:

```sh
python -m pip install -r recorder-v0.1/requirements.txt
```

## Read a journal

```sh
python recorder-v0.1/verify.py spec/examples/race-17-18.json --intent spec/examples/intent.json --profile spec/examples/profile.json
```

```text
Replayed operation f02144b9d8d82c38703fe836f453bf81 (local-recorder-L2/v1)
  #3  operation=active at 2026-12-01T07:59:59.915Z  resource=CONFIRMED_OWN at 2026-12-01T07:59:59.910Z  L2  action=send_conditional_cancel
  #7  operation=completed at 2026-12-01T08:00:00.155Z  resource=FOREIGN at 2026-12-01T08:00:00.165Z  L2  action=close_completed_operation
Record head: sha256:3d3a2ae1857d03437a62c0746dabbdc926cb5e0b41afa2216feecba350ff7693
Retained head: not supplied
```

At entry 3 the second client recognizes its own session and sends a cancellation that applies only to that session. At entry 7 the operation is completed and somebody else is using the channel. The journal keeps the two apart: what became of the operation, and who holds the resource now.

With `spec/examples/unknown.json` in place of the first file, the second client only ever saw "busy". The report says `unknown` and lists what was missing.

| You supply | Where it comes from |
| --- | --- |
| the journal | the recorder |
| `--intent` | the single-entry journal that was saved before the request went out |
| `--profile` | the registrar's profile, obtained separately from the journal |
| `--head` | optional: the hash of the last entry, kept outside the file; without it a journal that was cut short can also pass |

`--json` prints the result as JSON. Exit code 0 means the journal was replayed, 1 that it was refused, 2 that a file or an option is wrong. The reader works offline and understands the two profiles in this repository.

## Import it into a case

```sh
handoff-ledger keygen --out observer.pem
python recorder-v0.1/import_recorder.py spec/examples/race-17-18.json --intent spec/examples/intent.json --profile spec/examples/profile.json --steward on-call --key observer.pem --out recorder.case.json
```

The importer checks the journal with the reader above before it signs anything. The case asks whether a recording was seen active or completed. A signed cancellation alone does not count as proof that the recording began. Keep the journal, the intent and the profile: the replay cannot be repeated from the case.

## Run the experiment

```sh
python recorder-v0.1/run.py
```

This needs Node.js 22.18 or later. It starts a Python client and a TypeScript client against a simulated registrar, cuts the first one off and runs 13 cases and 11 further checks. [Results](results.md) shows what came out.

## The rules

[What the `spec` folder holds](../../spec/README.md) · [Verification rules](../../spec/verification.md) · [Journal schema](../../spec/flight-record.schema.json) · [Annotated journals](../../spec/examples/README.md)
