# Why track the effects separately?

A release spans at least two systems in the example. SQLite can establish that it has a registry row. Git can tell a successor where the release channel points now. Those answers leave a question about the earlier activation. The [Git and SQLite experiment](release-evidence.json) demonstrates the gap with two controlled process exits. Run `python examples/release_continuity.py` to repeat it. The Git profile trusts the local reflog writers and their convention for recording an operation ID.

A case describes the commitment and lists its required effects. A source profile identifies the observer, the subject it can speak for, the codes it can report and how long a resource observation stays fresh. A durable positive observation of an occurrence and a later change of occupant can sit in the same file. Definitive contradictory evidence calls for review. A missing entry in a history with unknown retention leaves the occurrence unresolved.

## What existing systems already provide

| Existing mechanism | What it contributes to this design |
| --- | --- |
| [gRPC status codes](https://grpc.io/docs/guides/status-codes/) and [Kafka delivery semantics](https://kafka.apache.org/41/design/design/) | A client deadline can expire after completion. Guarantees at an external destination depend on what that destination implements. |
| [Temporal activities](https://docs.temporal.io/activity-definition) and [TigerBeetle submission](https://docs.tigerbeetle.com/coding/reliable-transaction-submission/) | Use the provider's idempotency rules and stable identity when recovering work. |
| [Kubernetes deletion preconditions](https://kubernetes.io/docs/reference/kubernetes-api/definitions/delete-options-v1-meta/) and [etcd transactions](https://etcd.io/docs/v3.5/learning/api/#transaction) | Conditional changes belong at the point where state is changed. |
| [ROS 2 actions](https://design.ros2.org/articles/actions.html) | Acceptance of a cancellation and terminal cancellation are separate observations. |
| [OpenCheckpoint](https://opencheckpoint.org/specification/) and the [executor replacement draft](https://datatracker.ietf.org/doc/html/draft-schrock-agent-operation-continuity-00) | A successor can inherit an uncertain operation. Keep its identity and unresolved evidence during replacement. |
| [OpenTelemetry](https://opentelemetry.io/docs/concepts/components/), [CloudEvents](https://github.com/cloudevents/spec/blob/main/cloudevents/spec.md) and [OpenLineage](https://openlineage.io/docs/spec/object-model/) | A trace, an event and a processing run have useful identifiers. A source mapping records what each one identifies. |
| [OpenFGA](https://openfga.dev/docs/getting-started/perform-check) and [in-toto](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) | Authorization of an actor and a claim about a subject answer different questions. |
| [Pact](https://docs.pact.io/getting_started/how_pact_works), [Dapr](https://docs.dapr.io/concepts/components-concept/) and [Terraform providers](https://developer.hashicorp.com/terraform/plugin) | A source maintainer should be able to supply a versioned profile and run conformance checks independently. |

## When the extra record earns its keep

For one provider with a reliable history, the native SDK and its operator console may answer everything the next shift needs. A trace and a runbook may also suffice when mistakes are inexpensive and easy to reverse. A portable case becomes useful when several owners hold different parts of the answer and somebody else has to take responsibility for the whole case.

The local product has a recorder, an offline reader, a custody queue and Git and SQLite observation profiles. Reading those sources via MCP exercises real subprocess transport with local data. An independently maintained provider, an authenticated remote custody workflow and a hardware pilot each need separate evidence. A useful field comparison would measure the time to a justified decision, manual lookups, duplicate actions and incorrectly closed incidents. Repeated use by the team would be a stronger signal of demand than a successful demo.

The [catalogue](catalog.md) covers the packaging and user-facing tasks of 300 infrastructure repositories. Its [method](method.md) explains what was measured.

## History coverage during a handoff

The [offline two-condition example](../../examples/history_coverage.py) records the archive write as an occurrence and history coverage as a separate review-time state. A later unknown read leaves the case open and preserves the recorded write. Run it with `python -B examples/history_coverage.py`.

An actor or independent observer named in a `rules-2` plan may also give an effect a signed `history_coverage` observation. Supply `from_at` and `through_at` for the external history interval, `checked_at` for the time it was checked, a `complete` or `incomplete` status and a reason. The interval ends on or before the check, and the check occurs on or before receipt availability. The plan and its anchor remain the same.

An unresolved gap is visible in review and the queue. It prevents complete review while preserving the occurrence result. A strictly later complete observation from the same authorized observer for the same effect and exact interval resolves it. An incomplete report at the same check time keeps the gap open. The numbered receipt tape continues to describe custody of receipts. Completeness of an external history is an assertion by the signed observer.

Both observation forms can carry the extension on current plans. The command reader and `attest` accept it. Older receipts and arbitrary signed `facts` retain their existing interpretation. Readers without this extension reject an enriched receipt at validation.
