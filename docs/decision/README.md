# Decision Reconciliation v0.1 (experimental)

Use `reconcile` when a caller needs to know whether recorded effects met the decisions that governed them. The existing `review` command still reports what the observers saw. It does not infer a decision from a receipt.

A dispatcher has two orders for one parcel each. The warehouse confirms that one parcel left. There are two possible destinations, and the warehouse guarantees that one of those two readings is correct. Each order could have been filled. They cannot both have been filled by the one parcel.

From a checkout, after installation:

```sh
handoff-ledger reconcile docs/decision/tutorial/input.json --core
handoff-ledger reconcile docs/decision/tutorial/packet.json --trust docs/decision/tutorial/trust.json
```

Both commands output the same [result](tutorial/result.json). It reports one confirmed unit in the scope, no proven excess, `unknown` for each order and `discrepancy` overall. The two alternatives remain visible as a conflict. The trust file beside the packet is for this exercise only.

## Choose the input boundary explicitly

- `--core` takes [trusted normalized input](tutorial/input.json). It checks the policy binding but **does not authenticate the author or observer**.
- `--trust FILE` takes a [signed packet](tutorial/packet.json). Obtain the [pins and two public keys](tutorial/trust.json) through a separate trusted channel. The signatures cover the policy and the observation respectively. A rejected packet is never retried as unsigned input.

This profile is separate from a Ledger case. A case file cannot be used here directly. An application must establish the meaning and stability of source IDs, the units, attribution, policy terms and coverage before producing these documents. Existing case signatures do not authenticate a new profile document.

## Command and Python interface

By default exit 0 means a decision report was computed. Use `--require-conforms` for automation. With this flag a valid `unknown` or `discrepancy` result exits 3. Exit 1 returns a structured profile error. Exit 2 means a usage or file error. Treat any nonzero exit as a stop. This command does not perform or retry the operation.

```python
from pathlib import Path
from flightrecord.decision import reconcile_signed

base = Path("docs/decision/tutorial")
report = reconcile_signed((base / "packet.json").read_bytes(),
                          (base / "trust.json").read_bytes())
print(report)
```

`reconcile_core(data)` and `reconcile_signed(packet, trust)` take UTF-8 JSON bytes, so they can distinguish duplicate names, integer tokens and decimal notation. Both return dictionaries. Examine `error` before using `verdict`. No new runtime dependency is needed.

## What the reader decides

Use one source, one unit and positive, additive, immutable effects in a half-open UTC window. Corrections that subtract units, correlated choices across keys and multiple independent sources are outside this profile. A closed observation asserts key coverage, not certainty about the versions.

| Evidence for one key | Contribution |
| --- | --- |
| `unverified` | The event may be absent, or present with any positive quantity. |
| `occurred` | At least one unit. A separate `bound_to` claim may name the decision. |
| `exhaustive` | Exactly one listed version, including its quantity, assignment, time and terms together. |

An open history may have more events. For a closed order requiring ten units, alternatives of nine and eleven both violate it. With an open history, nine could still become ten. A missing upper bound is returned as null. An unproved zero is not an exact count.

The evaluator compares all joint possibilities. `conforms` means all meet the rules, `discrepancy` means none can, and `unknown` means both are possible. The overall result may differ from every individual verdict. It reports the scope separately from individual quantities. A positive `minimum_excess` is a proven excess over the scope cap. Otherwise the field is null. It does not measure every kind of violation.

Use the [input shapes](input.schema.json) and [result shapes](result.schema.json) together with the semantic checks. An event outside the case window, including at its right edge, is invalid even as an informational candidate. A posting outside the decision's own validity interval still counts and violates that decision. Keys remain typed and ordered. Repeated mismatch labels and their order have no effect on calculations.

The evaluator accepts up to 65,536 joint choices after deduplicating groups and alternatives. A larger problem returns `unsupported`. A processing failure is not an uncertain verdict. Evidence flags describe the input, not a list of policy failure reasons.

## Interchange

The two role signatures are Ed25519 over canonical UTF-8 objects, using Ledger's compact sorted-key encoding. Role keys and signatures here use lowercase hex. See the [encoding example](tutorial/encoding.json). Array order and duplicates are signed as supplied. Semantic deduplication follows integrity checks. The result digest identifies the original normalized input, not the signed wrapper.

All profile timestamps must be UTC seconds in the range 00:00:00 to 23:59:59. Use 00:00:00 of the next day to express midnight at the end of a day. The full normative specification is not part of this release.

This experimental profile evaluates one snapshot. It is not a signer, a policy authoring service or a statement of compatibility with a second implementation.