# MCP Handoff Ledger: Case handoff

A case is a business commitment with one or more required effects, written as one file: the plan, the signed observations of its effects, and the collector's notes of what it asked. A release can be in the registry while its channel activation is unresolved. A confirmed old activation and a different current revision can both be true. The same offline evaluator serves the CLI, custody queue and MCP reader.

## First use

From the checkout, install with `python -m pip install .`. The bundled cases come from actual local Git and SQLite runs. They can be used after installation from any directory.

```console
handoff-ledger example before
handoff-ledger example after
handoff-ledger example after --json --out received.json
handoff-ledger example after-0.3
```

`before` and `after` were written by this version through the collector and both providers. `before-0.3` and `after-0.3` are the same two windows as version 0.3.0 wrote them, byte for byte; they are read the way that version read them.

The example output includes the plan anchor and snapshot digest. For a real handoff obtain the plan anchor separately from the owner. An independent snapshot digest additionally pins which receipts were delivered. The bundled examples use pins shipped in the distribution.

```console
handoff-ledger review received.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST --json
handoff-ledger review received.json --anchor PLAN_DIGEST --require-complete
```

Exit 0 means successful replay. With `--require-complete`, every status other than `effects_confirmed` returns 3. Rejected evidence or a failing provider returns 1; I/O, missing dependency or command-line usage errors return 2. A review without `--at` assesses resource freshness at the current UTC time. `example` uses the recorded observation window. Every verdict concerns the supplied evidence.

## Give the next shift the case

```console
handoff-ledger queue --db shift.sqlite import received.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST
handoff-ledger queue --db shift.sqlite list
handoff-ledger queue --db shift.sqlite offer after_activation --actor release-engineering --to on-call --revision 1
handoff-ledger queue --db shift.sqlite accept after_activation --actor on-call --revision 2
handoff-ledger queue --db shift.sqlite history after_activation
handoff-ledger queue --db shift.sqlite export after_activation --out onward.json
handoff-ledger queue --db shift.sqlite list --owner on-call --html shift.html
```

Use the revision returned by the queue. An offer leaves the previous owner responsible until acceptance. A new receipt or a new request note withdraws an outstanding offer. A repeated import preserves the revision and owner. SQLite serializes competing imports and assignments. The case ID can be bound to only one plan in a queue. The local queue trusts its database writers; actor names are operator-supplied labels. Its custody history stays with that queue. Exports carry the original steward and the portable evidence. An HTML report is an offline view with current assignments and a stated evidence cutoff. Its case titles, owners and effect descriptions may identify an incident.

## Integrate a source

Start from the `plan` object in a [sample case](../flightrecord/samples/after.json). The engine accepts new declarative profiles without loading third-party code. Choose an exact, versioned profile name, its trusted observer public keys, native codes and their mapping. Declare each effect's subject, including the provider/account/resource identifiers needed to disambiguate it. An effect is a required historical occurrence unless it declares `"requires": "state"` (see [a requirement that is a state](#a-requirement-that-is-a-state)).

A plan written with this version carries `"rules": "flight-record/rules-2"` at its top level and a `witness` class on every profile; `handoff-ledger init` refuses a plan without the marker, and refuses a plan with the marker that leaves a profile without a class, naming that profile. The marker sits inside the plan, so the plan digest covers it. A plan without it is a file from an earlier version and is read as that version read it.

```console
handoff-ledger keygen --out observer.pem
handoff-ledger init plan.json --out initial.json
handoff-ledger attest initial.json observation.json --key observer.pem --effect register --observer registry-reader --anchor PLAN_DIGEST --out registry-branch.json
handoff-ledger merge registry-branch.json channel-branch.json --anchor PLAN_DIGEST --out handoff.json
```

Values in a `subject`, in `facts` and in a mapping are text: write `"3"`, not `3`. Copy the public key printed by `keygen` into the plan before initialization. Keep the unencrypted private key in an operator-controlled location. Each signer receives the trusted plan anchor. An observation contains the exact effect subject and the fields below; the subject values must match the plan. Use different destinations for each version. The writer refuses to overwrite an existing file.

```json
{
  "subject": {"registry": "release-registry", "operation": "release-204", "artifact": "build-204"},
  "outcome": "row_matches",
  "outcome_at": "2026-12-01T10:00:00Z",
  "resource": null,
  "resource_at": null,
  "facts": {"lookup": "present"}
}
```

The signed body binds the plan digest, exact subject, effect, observer, native codes, observation times, receipt availability time and descriptive facts, and for a numbered receipt its number, the digest of the receipt before it, the challenge and the run. Observation mapping belongs to the source owner. A profile author maps `confirmed` to positive proof that the required effect occurred, and `ruled_out` only to a definitive terminal contradiction. An empty lookup from an incomplete or expired history maps to `unknown`. Native transport errors should produce missing evidence or a failure to collect. They must never be translated into definitive absence. Export only approved facts; the portable file carries all included values in cleartext.

## Exactly once

A profile may map a native code to `repeated`: the source's own count shows that the effect occurred more than once. A `repeated` observation that is visible at the review cutoff (its receipt's availability time has passed) makes the effect `repeated` and the case `needs_review`. Together with a `ruled_out` observation it is a `conflict`. A plan that does not use `repeated` behaves as before: one positive observation confirms the effect, and further positive observations do not change that.

Counting is the source's job. The evaluator carries the source's verdict and does not count receipts, so "exactly once" is as good as the record the observer reads.

## A source with no witness of its own

A profile may declare who its observer is in relation to the system that performed the effect:

| `witness` | The observer is |
| --- | --- |
| `independent` | a separate system of record |
| `actor` | the performing system, reading its own record |
| `caller` | the party that asked for the effect and can state only what came back |

`review` prints the declared class at the end of each effect line, as `witness: caller`. The class belongs to the pair of observer and effect: a chat platform is the record of whether a reply arrived and only a caller for the work behind that reply, so one key may appear in two profiles with two classes.

Under a plan that carries the rules marker, an effect whose mapping says confirmed and whose witness class is `caller` reads `acknowledged`. A reply is all that observer holds. A case in which every effect is confirmed or acknowledged, and at least one is acknowledged, reads `acknowledged_only`.

The class is set once per profile, in a `witness` field beside `observers`, and covers every observer key of that profile. The evaluator checks only that the value is one of the three: it is the plan author's statement. It is part of the plan, so a changed class changes the plan digest.

```json
"turn-log/1": {"observers": {"bridge-turn-log": "OBSERVER_PUBLIC_KEY"}, "witness": "actor",
               "outcomes": {"ran_once": "confirmed", "ran_repeatedly": "repeated", "not_run": "unknown"},
               "resources": null, "fresh_for_ms": null}
```

When the caller is the only witness, the file states what the caller saw and signed. It cannot show a repeat the caller never saw. From the checkout, run `python examples/bridge_retry.py`. One chat event reaches a small bridge, which runs one turn (the work that produces the reply) and sends the reply to the chat platform. The first send fails, the bridge releases the event, and the platform delivers it again. One variant of the bridge has kept nothing and runs the turn a second time; the other has kept the prepared reply and sends it without a second turn.

| Bridge | Witness of the turn | Turns run | Turn | Case after the retry |
| --- | --- | ---: | --- | --- |
| reruns the turn on a retry | `actor` (its own turn log) | 2 | `repeated` | `needs_review` |
| reruns the turn on a retry | `caller` | 2 | `acknowledged` | `acknowledged_only` |
| keeps the prepared reply | `actor` (its own turn log) | 1 | `confirmed` | `effects_confirmed` |
| keeps the prepared reply | `caller` | 1 | `acknowledged` | `acknowledged_only` |

In the second row the bridge ran the turn twice. The caller received one reply and nobody else was asked, so the case stops at `acknowledged_only`: the file says a reply came back and says no more. The second and fourth rows read the same, which is the point. From the reply alone the two bridges cannot be told apart.

## What a witness cannot report

An observer can only report the outcome classes its profile maps a native code to. `review` works this out from the plan and prints it, before any receipt exists and for every review after:

```text
  turn  its witness cannot report: repeated, ruled_out
```

For the caller-only plan above this line names, in advance, the outcome the first bridge then produced. The JSON report carries the same list under `blind`. The list is about the profile's own vocabulary: it says what this file is unable to tell you, and it does not count the states of the real system. For a state requirement it names the resource readings the profile cannot give, as `resource:different`.

## A requirement to rule out an occurrence over history

Use `"requires": "history-absence-v1"` when absence is a conclusion about an entire requested window. Its subject carries `request_binding` (a SHA-256 digest of the canonical request identity) and UTC `start` and `end` for the half-open window. Only an actor or independent witness is accepted.

For this requirement the signed `history_coverage` includes `intervals` and `truncated`. An observation mapped to `ruled_out` requires complete, untruncated coverage whose intervals jointly cover exactly the subject window. Each interval must lie inside that window. A positive occurrence can be reported without coverage. All other observations for this requirement must include coverage, even when they only report uncertainty.

JSON review exposes the verified `history_absence_subject` and the boolean `coverage_admits_absence` for this requirement. The boolean says whether the latest signed coverage is enough to rule the occurrence out. It can be `true` while the outcome is `confirmed`. If newer coverage is not enough, the current negative outcome becomes `unknown` and the signed earlier receipt remains in the case. For a current `ruled_out`, `history_absence_response_digests` lists the SHA-256 claims from the latest supporting negative observations that supplied a `response_sha256` fact. Compare those claims with independently retained response evidence before relying on the absence for an action. A consumer authorizing an action on absence should verify its own plan and snapshot pins, match that subject, and require both `outcome: ruled_out` and `coverage_admits_absence: true`. Coverage is a signed source assertion checked by the verifier. The verifier cannot establish that the source returned every entry. Even a trusted source can accept an entry before queries can see it, and an entry can arrive after the read. `truncated: false` says that the source returned everything it found at `checked_at`. Earlier requirements and signed receipts retain their existing interpretation.

## A requirement that is a state

Some commitments are about how things stand when the case is reviewed. "The revoked grant opens nothing" is one. Declare such an effect with `"requires": "state"` on a profile that has a resource mapping. Its outcome then follows the fresh resource reading: `matches` gives `confirmed`, `different` gives `ruled_out`, two fresh readings that disagree give `conflict`, and a missing or expired reading gives `unknown`.

`python examples/revoked_access.py` runs a service that answers "revoked" and deletes only its own record, while the system that honours the grant still accepts it.

| Plan | Witness | Effect | Resource | Case |
| --- | --- | --- | --- | --- |
| the caller is the only witness | `caller` | `acknowledged` | `not_applicable` | `acknowledged_only` |
| upstream reads an occurrence | `independent` | `unknown` | `different` | `open` |
| upstream reads a state requirement | `independent` | `ruled_out` | `different` | `needs_review` |

An effect without the declaration keeps the two questions apart, as the release example needs: an activation that happened and a channel that has since moved on are both true.

## Connection worksheet

Before the first receipt exists, someone on the source's side makes three decisions.

| Decision | The question to answer | A bad answer looks like |
| --- | --- | --- |
| Confirming event | Which record, in which system, shows that this effect occurred for this subject? | "The call returned 200." That is the caller's view of a response, not a record of the effect. |
| Entitled signer | Who can read that record and is trusted to state it? Declare the class in `witness`. | The process that asked for the effect signs for the system that performed it, and the profile says `independent`. |
| Route of the plan digest | How does the recipient learn the plan digest without taking it from the file or from the sender's own output? | The person who wrote the plan also verifies the case. The digest then shows the file was not altered and says nothing about whether the plan was the agreed one. |

Counted work for the bridge example, as line ranges of `examples/bridge_retry.py` with blank lines included: one file; 43 lines for the bridge and the caller (`class Bridge` up to `def plans`); 62 lines for the two plans, the observations and the review (`def plans` up to `EXPECTED`). Between them the two plans hold 2 effects, 3 profiles and 7 native codes. The time a person needs to make the three decisions was not measured.

What the recipient saves on the same example: with the case file and the plan digest, one command (`handoff-ledger review CASE.json --anchor PLAN_DIGEST`) names the repeat and the witness; `python examples/bridge_retry.py --out DIR` writes the four case files and prints each plan digest. Without the case file there are two records in two places to find and compare, the bridge's turn log and the platform's delivery record, and the recipient has to know that both exist.

## The numbered tape

A plan may name collectors: the parties that ask observers to observe.

```json
"collectors": {"shift-collector": "COLLECTOR_PUBLIC_KEY"}
```

Create the collector's key with `handoff-ledger keygen`, as for an observer. Give each provider a state file outside the source it observes, and give the collector its name and key:

```console
handoff-ledger provider initial.json --anchor PLAN_DIGEST --effect register --kind sqlite --source registry.sqlite --key registry.pem --state registry-reader.state.json
handoff-ledger collect --bundle initial.json --effect register --anchor PLAN_DIGEST --collector shift-collector --collector-key collector.pem --out observed.json -- /absolute/path/to/trusted-provider
```

A source of your own takes `--kind command` and a reader: any program that reads the effect's subject as JSON on standard input and prints one observation as JSON. Only `outcome` is required; `facts`, `resource`, `outcome_at` and `resource_at` are optional, the subject comes from the plan, and a missing time is the moment the reader returned.

```console
handoff-ledger provider initial.json --anchor PLAN_DIGEST --effect upload --kind command --observer log-reader --key observer.pem --state log-reader.state.json --source jobs.jsonl -- python read_log.py jobs.jsonl
```

```python
# read_log.py: says whether the job log holds a finished upload for the subject's job
import json, sys
subject = json.load(sys.stdin)
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
hits = [r for r in rows if r["job"] == subject["job"] and r["step"] == "upload" and r["status"] == "done"]
print(json.dumps({"outcome": "done" if hits else "absent", "facts": {"matching_lines": str(len(hits))}}))
```

`--observer` names the observer in your plan's profile, and `--key` must be that observer's key. `--source` is optional here and only keeps the state file out of the source. A reader that exits with an error, prints something else or runs longer than 30 seconds leaves the request unanswered; it is never read as a negative observation. Put that provider line after the `--` of `collect`, as with the shipped kinds.

Three things then happen on every request.

- The collector draws a fresh challenge and sends it with the digest of the last receipt this case accepted from that observer.
- The provider signs a numbered receipt: its number, the digest of its previous receipt, the challenge and its run. It keeps the number and the digest in its state file, which it replaces in one step after signing. It never writes into the source.
- The collector signs a request note: what it asked and when, the receipt it held, the receipt it accepted and when. A request with no acceptable answer still gets its note, `collect` exits 1, and the note is in the output file. All the notes of one collector are numbered and linked in one line, whichever observer they are about.

One collector keeps one copy of the case and asks in sequence. Two copies asked by the same collector and merged later read as a fork of its notes; parallel branches take a collector key each.

A provider started without `--state` signs receipts without numbers. A provider whose state file is gone starts a new run with number 1 and names the receipt the collector held. The state file may not be the source, lie inside it, or sit beside it under a name that extends the source's name. SQLite itself may create `-shm` and `-wal` files beside a database in write-ahead mode when it is read; the database file stays byte for byte the same.

`review` lists what does not add up. Every mark sends the case to `needs_review`.

| Mark | The file shows |
| --- | --- |
| `gap` | a number inside a run is not in the file |
| `fork` | two receipts with one number, or two receipts that follow the same receipt |
| `broken_link` | a receipt that does not name the one before it, or a new run after a receipt that is not in the file |
| `restart` | a new run after a receipt that is in the file, or more than one run that starts without naming an earlier receipt |
| `unchained` | a receipt without a number, under a plan that names a collector |
| `unrequested` | a numbered receipt with no request note, under a plan that names a collector |
| `unanswered` | a request with no accepted receipt |
| `missing` | a request note that names a receipt absent from the file |
| `challenge` | an accepted receipt that does not carry its request's challenge, or one receipt noted as the answer to two requests |
| `head` | an accepted receipt that does not come after the receipt the collector held |
| `time` | a receipt stamped outside its request and acceptance, a reading older than its request, or a note dated after the review time |
| `note_gap`, `note_fork`, `note_link` | the same three faults in one collector's line of notes |

Two clocks on two machines are allowed to differ by 5 seconds on either side of a `time` comparison.

`python tests/tamper_table.py` runs six things an observer can do to its own receipts: withhold one, observe twice and hand over the second, stamp one earlier, stamp one later, report a class outside the mapping, and sign the history again afterwards. Run against the 0.3.0 release (`python tests/tamper_table.py PATH_TO_0.3.0_CHECKOUT`) it prints `acts 1 to 6 marked: 1 of 6`; run against this version it prints `acts 1 to 6 marked: 6 of 6`. `python tests/mutation_check.py` breaks one rule of the package at a time and requires the unit suite to fail each time.

### Case status

The first matching row gives the status of a case under the rules marker.

| Order | Status | Condition |
| --- | --- | --- |
| 1 | `needs_review` | an effect is `conflict`, `repeated` or `ruled_out`; or a resource reading is `conflict`; or the tape carries a mark |
| 2 | `effects_confirmed` | every effect is `confirmed` |
| 3 | `acknowledged_only` | every effect is `confirmed` or `acknowledged` |
| 4 | `open` | anything else |

### Receipt form

The JSON report says how a case was written, under `receipt_form`.

| Value | Meaning |
| --- | --- |
| `legacy` | the plan carries no rules marker: a file from version 0.3.0 or earlier. Its statuses and its text output are what that version gave |
| `empty` | no receipts yet |
| `unnumbered` | receipts without numbers only |
| `numbered` | numbered receipts only |
| `mixed` | both |

The text output prints `Receipts: numbered` (or the other forms) for every case except a legacy one.

```console
$ handoff-ledger example after-0.3
after_activation  effects_confirmed  |  Register the build and activate it on the release channel
```

### What the check establishes

For a plan that names a collector, and for a reader who was not there and who trusts that collector: every request the collector noted, answered or not; that no note was taken out of the middle of its notes; that the receipts in the file are numbered without holes and each follows the one before; that each accepted receipt answers its own request, was stamped between request and acceptance, and carries a reading no older than the request; and that a new run shows as one.

### Where the check's sight ends

A reading shows what the record held when it was read: a record changed before the reading, and what the observer says it read, are one reader's word about one record. The tape separates two parties and adds nothing when one party runs both the observer and the collector, which is the arrangement when `collect` starts the provider itself. It records the requests a collector noted, so a collector that does not ask, or does not note, leaves nothing to check, and an observer may read on its own and answer when the reading suits it, at the price of an unanswered request or a `restart`. The end of the file is held by a digest kept outside it: whoever holds the file can drop a collector's last notes together with their receipts, and the snapshot digest or any later note of that collector shows the cut. A fork shows when both branches reach the file. Under a plan that names no collector the tape is checked for holes and links only.

## Decision and interchange rules

- The [JSON Schema](../flightrecord/case.schema.json) describes the structural format. The evaluator also enforces key admission, unique field names, plan binding, effect references, valid UTC instants, observation chronology, signatures and canonical base64url. The profile format supports bounded integers, strings, arrays, objects and null. Field names are ASCII. Hash preimages use UTF-8 compact JSON, object keys sorted lexically, without ASCII escaping: RFC 8785 restricted to ASCII field names and integers. Binary values use unpadded base64url. Identifiers of plans, snapshots and signed bodies are prefixed lowercase SHA-256 digests.
- The owner pins the digest of the complete plan, including the observer keys and their permitted mappings. A signature attests to what that observer reported. An observer that reads a Git reflog has the trust level of that local source and its writers.
- A receipt becomes visible at its availability time. All three times in a receipt are written by its observer; Without a collector, `collect` additionally rejects a receipt stamped more than 5 seconds before its own request; with a collector the receipt is kept and `review` marks it `time`. Historical occurrence and current resource can have different observation times. Contradictory terminal claims require review, and so does a `repeated` occurrence. A cutoff retains historical positive evidence, while a resource observation expires after its inclusive `fresh_for_ms` interval. Conflicting resource readings at the latest fresh observation time produce `conflict`. A profile with no resource dimension reports `not_applicable`.
- Across effects, a conflict, a repeat, a definitive negative or a mark on the tape yields `needs_review`. Otherwise, an unresolved [history gap](product/design.md#history-coverage-during-a-handoff) leaves the case `open`. For cases without a reported gap, positive evidence from a record for every required effect yields `effects_confirmed`, and positive evidence in which a reply stands in for a record yields `acknowledged_only`. The remainder is `open`. A confirmed historical occurrence grants no current command authority.
- Merging operates on verified, signed receipt bodies and request notes. Branch order and duplicate imports do not change the merged sets. An independent snapshot pin detects receipt removal or reordering relative to that specific snapshot. Neither a plan pin nor a valid signature proves that an observer disclosed everything it knew. Signed files are portable; fresh data and command fencing depend on the source.

## Real transports and reproducible measurement

For the optional SDK transport, install `python -m pip install ".[mcp]"`. From the checkout run:

```console
python examples/case_handoff.py --mcp
```

This creates disposable local stores, commits a registry row, cuts the predecessor before or after Git activation, and advances the channel with a later release. The MCP client then requests fresh receipts from separate Git and SQLite provider processes. The producer serves the plan and ordered receipts to a receiver, which rebuilds the case and verifies independent pins. The demo also offers and accepts each case and produces a local HTML queue. `python examples/case_handoff.py` runs the same native scenarios without MCP. The demo provisions its own test trust and identities.

The provider's MCP surface is one tool, `observe_effect`, which never writes into the source it observes. Its source path, key, effect, state file and reader command are chosen when starting the process. The client cannot change them through tool arguments; the two optional arguments it may send are the collector's `challenge` and `head`. A separate snapshot server exposes `case_manifest`, `get_receipt` and `review_case`; it captures a single validated file at startup, and its manifest carries the request notes. The SDK receiver [example](../examples/mcp_receive.py) reconstructs the handed-off bytes in canonical form. For a custom connector, implement `observe_effect` to return a signed receipt as structured output, then run:

```console
handoff-ledger collect --bundle initial.json --effect register --anchor PLAN_DIGEST --out observed.json -- /absolute/path/to/trusted-provider
handoff-ledger serve observed.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST
```

The executable after `--` is local operator configuration. The included providers use the release example's table and branch conventions. A different schema needs a source mapping. The configured observers sign their own readings of Git and SQLite. Native providers can also be started explicitly with `handoff-ledger provider --help`.

## Read a v0.1 recording

From the checkout, with the original dependencies installed, run the existing `recorder-v0.1/verify.py` command as before. To import the verdicts, generate a local observer key, then run:

```console
python recorder-v0.1/import_recorder.py spec/examples/race-17-18.json --intent spec/examples/intent.json --profile spec/examples/profile.json --steward on-call --key observer.pem --out recorder.case.json
```

The importer verifies the original chain and registrar evidence with the v0.1 verifier before producing new signed observations. It preserves the native evidence references, head and observation times. An independently retained native head may be supplied with `--head`. The resulting plan asks whether an original recording was observed active or completed. A signed cancellation alone is not taken as proof that recording began. The original source journal, intent and trust profile remain necessary to independently repeat the native replay.

## Acceptance

```console
python -m unittest discover -s tests -v
python tests/tamper_table.py
python tests/mutation_check.py
python recorder-v0.1/run.py
python examples/case_handoff.py --mcp
```

The unit suite covers independent receipt branches, stale observations, time cutoffs, conflicting evidence, repeated occurrences, the declared witness class, what a witness cannot report, state requirements, the numbered tape through the shipped collector and a shipped provider, request notes, files written by 0.3.0, the three failure examples, case and snapshot pins, local custody races, output immutability and recorder imports. The unit suite needs `python -m pip install ".[test]"`; the v0.1 battery also needs Node.js 22.18+. The integration demo measures local subprocesses and synthetic release data. Independent vendor maintenance, remote peer authentication, real production incidents and demand remain separate validation steps.
