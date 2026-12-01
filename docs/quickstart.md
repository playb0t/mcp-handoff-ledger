# Replay an operation after a lost response

This guide covers the v0.1 recorder. For multi-effect cases, a local shift queue, native-source MCP adapters and archive import, use the [0.2 case guide](cases.md).

MCP Handoff Ledger helps a connector maintainer reconstruct what a replacement client knew when it took over an operation. The original recording can be complete even while a technician is using the same channel. Each decision therefore reports the original operation's status and a separate verdict about the observed resource, each with its own observation time.

## Try the offline reader

From the repository root, with Python 3.11 or later:

```sh
python -m pip install -r recorder-v0.1/requirements.txt
python recorder-v0.1/verify.py spec/examples/race-17-18.json --intent spec/examples/intent.json --profile spec/examples/profile.json
```

In the first decision, client B identifies its active session and records a conditional cancellation. The registrar's signed refusal binds that request to session 17, generation 41. Two subsequent reads establish that the operation completed and the channel now has a foreign session. The last decision reads `operation=completed` and `resource=FOREIGN`.

Run the same command with `spec/examples/unknown.json` as the first argument. B saw only "busy". The report shows `unknown`, `UNKNOWN` and the missing evidence. These are valid outcomes. An intent-only journal yields an empty decision history.

## Use your own record

Supply the exported v0.1 journal, the original single-entry intent saved before dispatch, and a registrar profile obtained independently of the journal. This reader implements the two local recorder profiles shipped in this repository. A different connector needs a mapping from its own observations, trust keys and session semantics to supported evidence. The sample public key belongs to the examples.

Add `--json` for CI and `--head` with an independently retained final entry hash to detect a shortened chain. With no retained head, a valid earlier prefix can also pass. Exit code 0 means successful replay, 1 means rejected data or unsupported profile, and 2 means invocation or file-access error. A recorded action describes a past decision. The reader runs offline and sends zero commands to the registrar.

## Measure what actually happened

Install Node.js 22.18+ and run `python recorder-v0.1/run.py` from the repository root. The simulator starts separate Python and TypeScript clients, cuts off client A and prints the evidence directory. In the race case the expected mutation counts are one sent, one rejected and zero applied. In the blind control all three counts are zero. Inspect `race/b-egress.json`, `race/registrar-events.json` and `race/samples.json` under that directory for the three observation points. Their results describe the local model over the measured time window.

The [executor replacement draft, §7](https://datatracker.ietf.org/doc/html/draft-schrock-agent-operation-continuity-00#section-7) describes continuity cases. [OpenCheckpoint, §10.3](https://opencheckpoint.org/specification/#103-side-effects-approvals-and-replay) sets rules for resuming uncertain operations. The v0.1 recorder simulator uses local subprocess pipes. The 0.2 evidence providers and case receiver support MCP stdio. Independently maintained connector interoperability remains to be demonstrated.
