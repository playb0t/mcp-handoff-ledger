# Changelog

## 0.7.0

- **Decision Reconciliation v0.1 (experimental)** adds the optional `handoff-ledger reconcile` command and Python APIs. Evaluate trusted normalized inputs with `--core` or check a signed packet against independent pins and keys with `--trust`.
- The result distinguishes `conforms`, `discrepancy` and `unknown` for each decision and for the group. Use `--require-conforms` in automation.
- Existing `review` reports, case files and receipt formats are unchanged. The new profile has a separate input format and adds no runtime dependency.

## 0.6.1

- `review --require-ruled-out EFFECT` is a gate for an event that must not have happened. It returns 0 only when every observer who looked has ruled the effect out over the whole window and nothing is left open, and otherwise says why. The report names the others under `unsettled_observers`. `--require-complete` cannot serve here: it succeeds when the event did happen.
- A receipt dated after the review was left out of the effects without a word. The text, the JSON report (`later_receipts`) and the queue page now name it. Outcomes and statuses are unchanged.
- `collect` checks the output name before it asks the observer. A taken name used to cost a signed receipt and its number.
- `collect` says why a reading failed. What the reader printed to standard error appears at the terminal and goes neither over MCP nor into the case.
- In a `conflict`, `outcome_evidence` names the receipts of both sides, a `repeated` one included.
- The documentation is rewritten as task pages, a reference and a page on where a verdict stops. The old addresses point to the new pages.
- New example `examples/log_window.py`: two logs with the same first page, and what a case says after a short read and after a full one.

Case files, signatures and digests are unchanged, and 0.6.0 reads every file that 0.6.1 writes.

## 0.6.0

- An effect can opt in to `history-absence-v1` with a request digest and an exact UTC window. Ruling out an occurrence requires signed, continuous coverage of that window with no truncation. Non-positive observations must report their coverage.
- A later coverage gap changes a current `ruled_out` outcome to `unknown` when the latest coverage is no longer enough. The earlier signed receipt stays in the case.
- JSON review exposes the verified subject, whether the latest coverage admits absence (`coverage_admits_absence`), and supporting signed response digests when available. A consumer can compare those digests with independently captured responses.

Coverage is what the source reported when it was read. An entry that the source had not yet made visible, or that arrived later, is outside it.

Existing case files and signatures remain readable. A 0.5.0 reader rejects a plan that uses `history-absence-v1`. Update readers before sharing cases that use the new requirement.

## 0.5.0

- Authorized observers can report an incomplete history interval in a signed observation. An unresolved gap keeps the case open while preserving confirmed effects. Review shows the gap in CLI, JSON and the HTML queue. A later check of the same interval by the same observer can resolve it.
- A state requirement now cites the resource observations and timestamp that determined its outcome.
- The offline history coverage example shows a confirmed write alongside uncertain coverage after a handoff.

Existing case files and signatures remain readable. A 0.4.1 reader rejects new observations that carry history coverage. Update the reader before sending those observations.

## 0.4.1

- `provider --kind command` serves a source of your own: `-- PROGRAM ARG ...` names a reader that gets the effect's subject as JSON on standard input and prints one observation as JSON. With `--state` its receipts are numbered, so any source reaches the numbered tape from the command line. `--observer` names the observer in the plan's profile.
- A value that is not text in a `subject`, in `facts` or in a mapping is refused with the name of the field.
- The guide gains the reader's contract with a ten-line example, and says that those values are text.

Why. A first-use session on 0.4.0 with a source that was neither Git nor SQLite reached a first accepted case file from the command line, and reached the numbered tape only through Python calls copied from `examples/case_handoff.py`: `provider --kind` offered two kinds. The same session lost an attempt to an error that did not name the field. No file format changes; a 0.4.0 case reads the same.

## 0.4.0

- **What a witness cannot report.** `review` lists, for every effect, the outcome classes its observer has no native code for. It is computed from the plan alone and printed before any receipt exists. The JSON report carries it under `blind`.
- **A reply acknowledges; a record confirms.** An effect whose witness class is `caller` reads `acknowledged` where it used to read `confirmed`, and a case that rests on such an effect reads `acknowledged_only`. `review --require-complete` returns 3 for it.
- **State requirements.** An effect may declare `"requires": "state"`. Its outcome then follows the fresh resource reading, so "revoked, and still accepted" reads `ruled_out` and the case `needs_review`.
- **The numbered tape.** A plan may name `collectors`. Providers started with `--state` sign numbered receipts that name the receipt before them, the collector's challenge and their run. `collect --collector NAME --collector-key KEY` sends the challenge and signs a numbered request note for every request, answered or not; in the library this is `collect.request`, and `collect.collect` keeps its signature and return value. `review` lists the marks: `gap`, `fork`, `broken_link`, `restart`, `unchained`, `unrequested`, `unanswered`, `missing`, `challenge`, `head`, `time`, `note_gap`, `note_fork`, `note_link`. Every mark sends the case to `needs_review`.
- **A rules marker in the plan.** A plan written with this version carries `"rules": "flight-record/rules-2"` and a `witness` class on every profile. `init` refuses a plan without them. The marker is inside the pinned plan, so the plan digest covers which reading applies.
- New examples `examples/stale_grant.py` and `examples/revoked_access.py`. `examples/bridge_retry.py` gives the delivery of the reply its own profile: for that effect the platform is the record.
- `tests/tamper_table.py` and `tests/mutation_check.py` reproduce the figures below.
- The local queue lists `acknowledged_only` and takes in a file whose only addition is a request note.

Measured, by command. `python tests/tamper_table.py` runs six things an observer can do to its own receipts (withhold one; observe twice and hand over the second; stamp one earlier; stamp one later; report a class outside the mapping; sign the history again afterwards). Against the 0.3.0 release it prints `acts 1 to 6 marked: 1 of 6`, against this version `acts 1 to 6 marked: 6 of 6`. `python tests/mutation_check.py` makes one textual break in the package at a time and requires the unit suite to fail; it prints `mutants: 60  killed: 60  survived: 0  stale: 0`.

What the tape does not show is stated once, in the guide under "Where the check's sight ends". In short: a record changed before it was read; an observer and a collector run by one party, which is the case when `collect` starts the provider itself; requests a collector did not note; the end of a collector's line of notes without a snapshot digest kept outside the file. One collector keeps one copy of a case and asks in sequence.

Compatibility, as measured. A plan without the rules marker is read as 0.3.0 read it: the two samples written by 0.3.0 ship unchanged as `before-0.3.json` and `after-0.3.json`, review to the same statuses, and print the same text. A witness class in such a plan keeps the meaning it had in 0.3.0: it is printed, and a reply still reads `confirmed` there. `before.json` and `after.json` are new files written by this version through the collector and both providers. A 0.3.0 reader refuses a plan that carries `rules`, `collectors` or `requires`, and refuses a numbered receipt or a file with request notes. The JSON report gains `blind`, `tape` and `receipt_form`.

How the tape was chosen. The observer is started and keyed by the party whose system it reads, and nothing in this project can change that. What can change is how many of its acts leave no trace. A counter alone does not hold, because the key holder can sign a clean history afterwards; the collector therefore keeps the last receipt it accepted and sends it with the next request, and writes its own numbered note of each request. A recorder that only watches calls from the caller's side was set aside: it never sees the record of the system that performed the effect.

## 0.3.0

- A profile can map a native code to `repeated`. The effect then reads `repeated` and the case `needs_review`, separately from `conflict`.
- A profile can declare its observer's `witness` class (`independent`, `actor`, `caller`). `review` prints it. For a profile without it the text output is unchanged and the JSON report reads `undeclared`.
- New example `examples/bridge_retry.py`: a lost reply, a retried event, and what an `actor` witness and a `caller` witness can each show.
- The integration guide gains a connection worksheet and the case of a source with no witness of its own.
- The v0.1 TypeScript client rejects non-ASCII field names, as the Python readers do.

How "exactly once" was chosen. Requirements set first: existing case files and signatures stay valid byte for byte; a 0.2 reader must not read a case with a repeat as confirmed; old cases keep their verdicts; a profile author needs no code; a repeat is told apart from a conflict. A new outcome class met all five, because the 0.2 reader refuses a plan with an unknown outcome class or an unknown profile field instead of ignoring it. An occurrence counter with a cardinality on the effect was set aside: it makes the evaluator count receipts, and receipts are not occurrences. A new format version was set aside: it would cost every author a migration for a rule a plan opts into.

Compatibility, as measured: both bundled samples are byte-identical and review to the same verdicts under 0.2 and 0.3. A 0.2 reader given a 0.3 plan that uses `repeated` or `witness` rejects it. The JSON report gains a `witness` key on every effect row; the text output of a case without the field is unchanged. A 0.3 plan that uses neither keeps its digests and reviews the same under 0.2.

## 0.2.0

- Multi-effect cases: a plan, required effects and Ed25519-signed observations in one portable file.
- Offline review with a plan digest and an optional snapshot digest.
- Local shift queue in SQLite with offers bound to a case revision.
- Git and SQLite observers, an MCP stdio provider, a collector and a read-only case server.
- Import of v0.1 recorder journals. The v0.1 recorder lives in `recorder-v0.1/`.

## 0.1.0

- Recorder, offline reader and the 13-case acceptance battery for a lost response between two clients.
