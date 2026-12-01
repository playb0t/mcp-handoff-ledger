# Recorder verification, version 0.1

The [schema](flight-record.schema.json) describes the file for one recorder operation. The [example profile](examples/profile.json) pins the registrar, its key, the clock and the client's permissions.

## File and chain

Start with the original single-entry journal received from the owner. The first entry must be `INTENT`, with sequence zero and a null previous hash. Its operation ID and version must match the header. The producer chooses a random ID of at least 16 bytes, encoded as lowercase hex. Each later sequence number increases by one. Timestamps use UTC with milliseconds and a trailing Z.

The local profile uses canonical UTF-8 JSON with ordered keys, safe integers and no duplicate names. The supplied cross-language vectors exercise a subset of RFC 8785. The intent digest covers an object containing `target_id`, `action`, `canonical_params` and `owner_binding`. The internal channel ID is part of the parameters. Each entry hash covers the entry without its own hash or optional author signature. The previous hash and the complete embedded registrar receipt are included. Digests use the prefix `sha256:` and lowercase hex. Evidence references point backwards to entries in this chain.

A separately retained head digest lets the reader catch truncation to an otherwise valid prefix. The schema reserves an author signature field. The basic verifier has no author signing keys configured and rejects entries carrying that field. L2 registrar receipts are verified with Ed25519.

| Entry | When it is written |
| --- | --- |
| `INTENT` | A saves the intent before sending the first request. An intent-only file can be handed to B. |
| `EVIDENCE` | The collecting client records the request, its times, the response or transport error, and the source. |
| `HANDOFF_VERDICT` | B records what happened to the original operation, what currently occupies the resource, missing evidence and its chosen action. This entry must be durable before B sends a write. |
| `RESOLUTION` | A terminal outcome references the decision and the observations that support it. The schema also defines referral to a person. The shipped recorder readers replay confirmed completion and cancellation. |

Writers publish the complete next journal under an exclusive lock after checking the expected predecessor. On a conflict they preserve the competing data. The local harness independently checks the write barrier at dispatch.

## Receipts

The registrar signs the canonical bytes of the complete `response.payload`. Verify its signature with the pinned key. Check the response kind, target, channel, request digest and challenge against the actual request. Every send gets a fresh challenge. Compare source observation time, client receipt time and journal entry time separately. An invalid signature or request binding stops processing.

The history lookup concerns the original operation. The channel lookup concerns its current occupant. A conditional cancellation receipt describes the disposition of that command. After refusal, B obtains fresh history and a fresh channel observation before identifying the current session. A successful cancellation also needs a subsequent state observation before the original operation can be closed.

## Decisions and authority

Each of the two conclusions carries its own observation time, clock and evidence reference. B derives the evidence level from the observation. L0 supplies a bare status. L1 requires an explicitly trusted local channel and matching fields. L2 uses a verified registrar signature. In the example profile an observation aged exactly 500 ms is still fresh. At 501 ms it is stale.

| Resource verdict | Evidence required | Available response |
| --- | --- | --- |
| `CONFIRMED_OWN` | Fresh matching operation, intent, owner, channel and session | Observe if permitted. To cancel, also check current authority, freshness and the addressed generation. |
| `FOREIGN` | A trusted observation identifies a different active operation or owner | Record the difference and leave the session alone. |
| `NOT_STARTED` | Authoritative absence over the applicable history and a free resource | A retry needs the original ID, valid TTL, current permission and atomic deduplication at the registrar. |
| `UNKNOWN` | Evidence is missing, inconsistent, too old or too weak | Record the gap. Read again or refer for review. Send no change to the resource. |

A completed original recording can coexist with a foreign live session. The client's objective determines which permitted action it selects. A positive identification alone cannot authorize a cancellation. A conditional write addresses the exact operation, intent, owner, target, channel, session ID and generation. The registrar checks the precondition and applies or rejects the change under the same lock.

## Broken connections

B persists a failed exchange and an `unknown / UNKNOWN` verdict if the pipe closes or the reply times out. The default timeout is 10 seconds, configurable through `FR_REPLY_TIMEOUT_MS`. On an uncertain mutation the journal records `outcome_unknown`. B exits with code 75. Before reconnecting, the driver independently replays the checkpoint, then supplies its head through `FR_RESUME_HEAD`. The fresh process starts by reading. The driver allows two reconnections, delayed by 100 and 200 ms. Operator review can use the retained checkpoint after that budget expires.

When A receives a valid startup acknowledgement, it preserves the signed `start_ack` in its journal. The separately saved single-entry intent remains available for replay. B can start from either accepted form and obtains fresh evidence before intervening. The local L1 cancellation path requires explicit profile permission for that level. [Measured cases](../docs/acceptance.md)
