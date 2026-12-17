# Case file

A case is one JSON file. [`case.schema.json`](../../flightrecord/case.schema.json) describes its structure, and you can validate against it with any JSON Schema tool. A review checks more than a schema can: signatures, references between the parts, and the order of times. This page lists every field.

| Field | Meaning |
| --- | --- |
| `format` | `flight-record/case-1` |
| `plan` | the [plan](#plan) |
| `receipts` | a list of signed [receipts](#receipt); it may be empty |
| `requests` | a list of signed [request notes](#request-note); present once a collector has asked |

No object in a case may have a field that is not listed here.

## Plan

| Field | Required | Meaning |
| --- | --- | --- |
| `id` | yes | the name of the case; a queue holds one case per name |
| `title` | yes | one line for people |
| `steward` | yes | who is responsible; a queue makes this the first owner |
| `rules` | yes | `flight-record/rules-2`, the edition of the review rules this plan is read with |
| `effects` | yes | a list of [effects](#effect) |
| `profiles` | yes | [profiles](#profile) by name |
| `collectors` | no | collectors by name, each with its public key |

### Effect

| Field | Required | Meaning |
| --- | --- | --- |
| `id` | yes | the name of the effect, unique in the plan |
| `title` | yes | the effect in words, as something that can happen |
| `profile` | yes | the name of the profile whose observers may speak about it |
| `subject` | yes | what exactly is meant: names and text values, at least one |
| `requires` | no | `occurrence` (the default), `state` or `history-absence-v1` |

With `history-absence-v1` the subject has exactly three fields: `request_binding` (a `sha256:` digest of the question), `start` and `end`. The window includes `start` and excludes `end`.

### Profile

| Field | Required | Meaning |
| --- | --- | --- |
| `observers` | yes | observers by name, each with its public key |
| `witness` | yes | `independent`, `actor` or `caller` |
| `outcomes` | yes | the source's codes, each mapped to `confirmed`, `repeated`, `ruled_out`, `pending` or `unknown` |
| `resources` | yes | the source's readings of a state, each mapped to `matches`, `different` or `unknown`; `null` when there is no state to read |
| `fresh_for_ms` | yes | how long a reading of the state counts, in milliseconds, the last one included; `null` when `resources` is `null` |

## Observation

This is one reading before it is signed. You write it to a file for `attest`, or your reader prints it for `provider --kind command`.

| Field | In a file for `attest` | Printed by a reader |
| --- | --- | --- |
| `subject` | required, equal to the subject in the plan | not allowed; it is taken from the plan |
| `outcome` | required: a code from `outcomes` | required |
| `outcome_at` | required: when the outcome was read | optional; the moment the reader returned |
| `resource` | required: a code from `resources`; `null` when the profile has `"resources": null` | required when the profile has `resources`; otherwise leave it out |
| `resource_at` | required: when the state was read; `null` when `resource` is `null` | optional; the moment the reader returned |
| `facts` | required: names and text values, may be `{}` | optional |
| `history_coverage` | [see below](#history-coverage) | the same |

A complete file for `attest`:

```json
{
  "subject": {"job": "report-0412"},
  "outcome": "done",
  "outcome_at": "2026-12-16T10:00:00Z",
  "resource": null,
  "resource_at": null,
  "facts": {"matching_lines": "1"}
}
```

### History coverage

`history_coverage` says which stretch of a history the observer searched. Any `actor` or `independent` observer may add it. Under `history-absence-v1` it is required for every answer except a found event.

| Field | Meaning |
| --- | --- |
| `from_at`, `through_at` | the stretch that was meant to be covered |
| `checked_at` | when the source was asked; not before `through_at` |
| `status` | `complete` or `incomplete` |
| `reason` | one line for people |
| `intervals` | only under `history-absence-v1`: the stretches that were searched, each with `start` and `end` |
| `truncated` | only under `history-absence-v1`: `true` when the source had more than it returned |

A reading that maps to `ruled_out` is accepted only when `status` is `complete`, `truncated` is `false`, `from_at` and `through_at` equal the window of the subject, and the intervals cover that window without a hole.

## Receipt

A receipt has a `body` and a `signature`. The body holds the observation and these fields:

| Field | Meaning |
| --- | --- |
| `type` | `flight-record/observation-1`, or `flight-record/observation-2` for a numbered receipt |
| `plan` | the plan digest |
| `effect`, `observer` | what the reading is about and who signed it |
| `at` | when the receipt became available; neither reading may be later |

A numbered receipt also has:

| Field | Meaning |
| --- | --- |
| `seq` | its number within the run, from 1 |
| `prev` | the digest of the receipt before it, or `null` |
| `challenge` | the value the collector sent with this request, or `null` |
| `run` | a name for the run; an observer that lost its state starts a new one |

## Request note

A collector signs one note per request, whether or not it got an answer.

| Field | Meaning |
| --- | --- |
| `type` | `flight-record/request-1` |
| `plan`, `effect`, `observer`, `collector` | who asked whom about what |
| `challenge` | a fresh random value |
| `head` | the digest of the last receipt this case had accepted from that observer, or `null` |
| `asked_at` | when the request was made |
| `receipt`, `accepted_at` | the digest of the accepted receipt and the time, or `null` for both |
| `seq`, `prev` | the note's own number and the digest of the note before it |

## Digests and signatures

A digest is `sha256:` and 64 lowercase hex digits, computed over the canonical form of a JSON value: UTF-8, object keys sorted, no spaces, characters outside ASCII written as they are. This is RFC 8785 restricted to ASCII field names and whole numbers. Reformatting a file does not change its digests.

| Digest | Computed over |
| --- | --- |
| plan digest | `plan` |
| snapshot digest | the whole file |
| the ID of a receipt or a note | its `body` |

Signatures are Ed25519 over the canonical form of `body`. Keys and signatures are written in base64url without padding: 43 and 86 characters.

To compute the digest of a plan you wrote yourself:

```sh
python -c "import json; from flightrecord.codec import digest; print(digest(json.load(open('plan.json', encoding='utf-8'))))"
```

## Names, text, times and numbers

- **Names** (`id` fields, codes, observers, field names in `subject` and `facts`): ASCII letters, digits and `_ . / : -`, beginning with a letter or a digit, at most 128 characters.
- **Text** (titles, reasons, values in `subject` and `facts`): 1 to 1,024 printable characters on one line. Counts are text too: `"3"`.
- **Times**: UTC with a `Z` at the end and up to six decimals, such as `2026-12-16T10:00:00.250000Z`.
- **Numbers**: whole numbers only.

## Limits

| What | At most |
| --- | ---: |
| a case file | 16 MiB |
| receipts; request notes | 10,000 each |
| effects in a plan | 1,024 |
| profiles in a plan | 128 |
| observers in a profile | 64 |
| collectors in a plan | 16 |
| codes in `outcomes` or `resources`; entries in `subject` or `facts` | 64 each |
| intervals in `history_coverage` | 128 |
| `fresh_for_ms` | 31,536,000,000 (365 days) |

## Cases without `rules`

Files from version 0.3.0 and earlier have no `rules` field. They stay readable, with the answers that version gave: a reply still counts as `confirmed`, and there are no marks. `init` does not write such files any more.
