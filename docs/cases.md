# MCP Handoff Ledger 0.2: Case handoff

A case is a business commitment with one or more required effects. A release can be in the registry while its channel activation is unresolved. A confirmed old activation and a different current revision can both be true. The same offline evaluator serves the CLI, custody queue and MCP reader.

## First use

From the checkout, install with `python -m pip install .`. The two bundled cases come from actual local Git and SQLite runs. They can be used after installation from any directory.

```console
handoff-ledger example before
handoff-ledger example after
handoff-ledger example after --json --out received.json
```

The example output includes the plan anchor and snapshot digest. For a real handoff obtain the plan anchor separately from the owner. An independent snapshot digest additionally pins which receipts were delivered. The bundled examples use pins shipped in the distribution.

```console
handoff-ledger review received.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST --json
handoff-ledger review received.json --anchor PLAN_DIGEST --require-complete
```

Exit 0 means successful replay. With `--require-complete`, an open or disputed case returns 3. Rejected evidence or a failing provider returns 1; I/O, missing dependency or command-line usage errors return 2. A review without `--at` assesses resource freshness at the current UTC time. `example` uses the recorded observation window. Every verdict concerns the supplied evidence.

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

Use the revision returned by the queue. An offer leaves the previous owner responsible until acceptance. New evidence withdraws an outstanding offer. A repeated import preserves the revision and owner. SQLite serializes competing imports and assignments. The case ID can be bound to only one plan in a queue. The local queue trusts its database writers; actor names are operator-supplied labels. Its custody history stays with that queue. Exports carry the original steward and the portable evidence. An HTML report is an offline view with current assignments and a stated evidence cutoff. Its case titles, owners and effect descriptions may identify an incident.

## Integrate a source

Start from the `plan` object in a [sample case](../flightrecord/samples/after.json). The engine accepts new declarative profiles without loading third-party code. Choose an exact, versioned profile name, its trusted observer public keys, native codes and their mapping. Declare each effect's subject, including the provider/account/resource identifiers needed to disambiguate it. All effects in this version are required historical occurrences. An effect such as "keep the current channel on this revision forever" needs a different business criterion.

```console
handoff-ledger keygen --out observer.pem
handoff-ledger init plan.json --out initial.json
handoff-ledger attest initial.json observation.json --key observer.pem --effect register --observer registry-reader --anchor PLAN_DIGEST --out registry-branch.json
handoff-ledger merge registry-branch.json channel-branch.json --anchor PLAN_DIGEST --out handoff.json
```

Copy the public key printed by `keygen` into the plan before initialization. Keep the unencrypted private key in an operator-controlled location. Each signer receives the trusted plan anchor. An observation contains the exact effect subject and the fields below; the subject values must match the plan. Use different destinations for each version. The writer refuses to overwrite an existing file.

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

The signed body binds the plan digest, exact subject, effect, observer, native codes, observation times, receipt availability time and descriptive facts. Observation mapping belongs to the source owner. A profile author maps `confirmed` to positive proof that the required effect occurred, and `ruled_out` only to a definitive terminal contradiction. An empty lookup from an incomplete or expired history maps to `unknown`. Native transport errors should produce missing evidence or a failure to collect. They must never be translated into definitive absence. Export only approved facts; the portable file carries all included values in cleartext.

## Decision and interchange rules

- The [JSON Schema](../flightrecord/case.schema.json) describes the structural format. The evaluator also enforces key admission, unique field names, plan binding, effect references, valid UTC instants, observation chronology, signatures and canonical base64url. The profile format supports bounded integers, strings, arrays, objects and null. Field names are ASCII. Hash preimages use UTF-8 compact JSON, object keys sorted lexically, without ASCII escaping: RFC 8785 restricted to ASCII field names and integers. Binary values use unpadded base64url. Identifiers of plans, snapshots and signed bodies are prefixed lowercase SHA-256 digests.
- The owner pins the digest of the complete plan, including the observer keys and their permitted mappings. A signature attests to what that observer reported. An observer that reads a Git reflog has the trust level of that local source and its writers.
- A receipt becomes visible at its availability time. All three times in a receipt are written by its observer; `collect` additionally rejects a receipt stamped before its own request. Historical occurrence and current resource can have different observation times. Contradictory terminal claims require review. A cutoff retains historical positive evidence, while a resource observation expires after its inclusive `fresh_for_ms` interval. Conflicting resource readings at the latest fresh observation time produce `conflict`. A profile with no resource dimension reports `not_applicable`.
- Across effects, a conflict or definitive negative yields `needs_review`. Otherwise, positive evidence for every required occurrence yields `effects_confirmed`. The remainder is `open`. A confirmed historical occurrence grants no current command authority.
- Merging operates on verified, signed receipt bodies. Branch order and duplicate imports do not change the merged receipt set. An independent snapshot pin detects receipt removal or reordering relative to that specific snapshot. Neither a plan pin nor a valid signature proves that an observer disclosed everything it knew. Signed files are portable; fresh data and command fencing depend on the source.

## Real transports and reproducible measurement

For the optional SDK transport, install `python -m pip install ".[mcp]"`. From the checkout run:

```console
python examples/case_handoff.py --mcp
```

This creates disposable local stores, commits a registry row, cuts the predecessor before or after Git activation, and advances the channel with a later release. The MCP client then requests fresh receipts from separate Git and SQLite provider processes. The producer serves the plan and ordered receipts to a receiver, which rebuilds the case and verifies independent pins. The demo also offers and accepts each case and produces a local HTML queue. `python examples/case_handoff.py` runs the same native scenarios without MCP. The demo provisions its own test trust and identities.

The provider's MCP surface is one read-only tool, `observe_effect`. Its source path, key and effect are chosen when starting the process. The client cannot change them through tool arguments. A separate snapshot server exposes `case_manifest`, `get_receipt` and `review_case`; it captures a single validated file at startup. The SDK receiver [example](../examples/mcp_receive.py) reconstructs the handed-off bytes in canonical form. For a custom connector, implement `observe_effect` to return a signed receipt as structured output, then run:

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
python recorder-v0.1/run.py
python examples/case_handoff.py --mcp
```

The unit suite covers independent receipt branches, stale observations, time cutoffs, conflicting evidence, case and snapshot pins, local custody races, output immutability and recorder imports. The unit suite needs `python -m pip install ".[test]"`; the v0.1 battery also needs Node.js 22.18+. The integration demo measures local subprocesses and synthetic release data. Independent vendor maintenance, remote peer authentication, real production incidents and demand remain separate validation steps.
