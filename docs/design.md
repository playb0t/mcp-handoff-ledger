# Why track the effects separately?

A release worker registers a build, switches the release channel and stops. When the next shift looks, the registry holds the build and the channel points at a newer one. Did this build ever go live?

One word, done or not done, cannot answer that. The operation had two effects in two systems, and each system can speak only about its own.

![Two runs. In one, the worker stopped before activation: the build is registered, the reflog has no matching entry, and the case is open. In the other it stopped after activation: the reflog recorded it, and the case is effects_confirmed. Both runs ended on a newer Git revision.](../assets/diagrams/release-reflog.svg)

`python examples/release_continuity.py` makes both runs, one stopped just before the switch and one just after. Looked at afterwards, they are the same: the row is there and the channel has moved on. Only the channel's history tells them apart. [The recorded results](evidence/release-evidence.json) are in the repository.

## The decisions behind the format

**One answer for each effect.** The registry may be settled while the channel is not. A single verdict would have to round one of them.

**An event is not a state.** "The build went live" stays true after the channel moves on. "The key opens nothing" can stop being true a minute later. So an event keeps its answer, and a reading of a state expires.

**Unknown is an answer.** A lost reply, an empty search and an expired reading all end as `unknown`. A retry that takes any of them for a no does the work twice.

**A reply is not a record.** The plan says whether an observer reads the record of the effect or only heard back from it, and the second kind can give no more than `acknowledged`.

**The questions come first.** The plan is written before the evidence, and its digest travels by another route. Otherwise the sender could choose the questions to fit the answers.

**The source does the counting.** Whether something happened twice is for the source to say. If the review counted receipts, it would count how often somebody looked.

**The one who asks takes notes.** Numbers on receipts alone would not be enough, because an observer can sign a clean series again afterwards. The collector therefore sends a fresh challenge with each request and keeps a signed note of it.

**A "no" needs its range.** "No errors" says something only together with the stretch of time that was searched. Under `history-absence-v1` the two are signed together.

## What existing systems already provide

None of this replaces what the systems involved can do for themselves.

| System | What it already gives you |
| --- | --- |
| [gRPC status codes](https://grpc.io/docs/guides/status-codes/), [Kafka delivery semantics](https://kafka.apache.org/41/design/design/) | A deadline can expire after the work was done, and what is guaranteed at the destination depends on the destination. |
| [Temporal activities](https://docs.temporal.io/activity-definition), [TigerBeetle submission](https://docs.tigerbeetle.com/coding/reliable-transaction-submission/) | Safe retries, through the provider's own idempotency rules and a stable identity. |
| [Kubernetes deletion preconditions](https://kubernetes.io/docs/reference/kubernetes-api/definitions/delete-options-v1-meta/), [etcd transactions](https://etcd.io/docs/v3.5/learning/api/#transaction) | A condition checked where the state is changed. A case cannot do that for you. |
| [ROS 2 actions](https://design.ros2.org/articles/actions.html) | "The cancellation was accepted" and "it is cancelled" as two separate observations. |
| [OpenCheckpoint](https://opencheckpoint.org/specification/), the [executor replacement draft](https://datatracker.ietf.org/doc/html/draft-schrock-agent-operation-continuity-00) | Rules for a successor that inherits an uncertain operation. |
| [OpenTelemetry](https://opentelemetry.io/docs/concepts/components/), [CloudEvents](https://github.com/cloudevents/spec/blob/main/cloudevents/spec.md), [OpenLineage](https://openlineage.io/docs/spec/object-model/) | Identifiers for a trace, an event and a run, which a reader can put into `facts`. |
| [OpenFGA](https://openfga.dev/docs/getting-started/perform-check), [in-toto](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) | Whether an actor is allowed to do something, and what is claimed about a subject: two different questions. |
| [Pact](https://docs.pact.io/getting_started/how_pact_works), [Dapr components](https://docs.dapr.io/concepts/components-concept/), [Terraform providers](https://developer.hashicorp.com/terraform/plugin) | A model for adapters that the owner of a system maintains and tests. |

## When you do not need it

If one system holds the whole history, ask that system. If a mistake is cheap and easy to undo, a trace and a runbook do the job. A case earns its place when several owners hold parts of the answer and somebody else has to take responsibility for the whole.

Nobody has yet compared handoffs with and without a case in daily work. Such a comparison would measure the time to a justified decision, the lookups by hand, the actions done twice and the incidents closed in error.
