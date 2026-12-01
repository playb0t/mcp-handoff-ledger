# Changelog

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
