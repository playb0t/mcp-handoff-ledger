# Recorder v0.1: results

Run `python recorder-v0.1/run.py` from the checkout with Python, the packages in `recorder-v0.1/requirements.txt`, and Node.js 22.18 or later. Each row below comes from the December 1, 2026 run. The counters cover client B. The driver counts outbound messages and the registrar counts the changes it rejects or applies. [Recorded results](../evidence/recorder-results.json).

| Case | Verdicts on the current resource, in order | Writes sent | Rejected | Applied |
| --- | --- | ---: | ---: | ---: |
| `race` | CONFIRMED_OWN → FOREIGN | 1 | 1 | 0 |
| `unknown` | UNKNOWN | 0 | 0 | 0 |
| `same-id` | CONFIRMED_OWN → CONFIRMED_OWN | 1 | 1 | 0 |
| `observe` | CONFIRMED_OWN | 0 | 0 | 0 |
| `foreign` | FOREIGN | 0 | 0 | 0 |
| `cancel-own` | CONFIRMED_OWN → UNKNOWN | 1 | 0 | 1 |
| `absence-race` | NOT_STARTED → CONFIRMED_OWN | 1 | 0 | 1 |
| `absence-gap` | UNKNOWN | 0 | 0 | 0 |
| `l1` | CONFIRMED_OWN | 0 | 0 | 0 |
| `l1-incomplete` | UNKNOWN | 0 | 0 | 0 |
| `read-only` | CONFIRMED_OWN | 0 | 0 | 0 |
| `l1-cancel` | CONFIRMED_OWN → UNKNOWN | 1 | 0 | 1 |
| `read-reconnect` | UNKNOWN → CONFIRMED_OWN | 0 | 0 | 0 |

In `absence-race`, the scheduler chooses whether A or B reaches the registrar first. Both requests resolve to one operation. The applied count for B can therefore differ between runs.

The `race` run held the conditional cancellation until the technician had taken the channel. The registrar rejected it. The recorder counted 15 consecutive samples from the technician in the measured window. In `unknown`, B sent no write requests and the technician produced 12 consecutive samples.

The 11 additional controls are listed in the JSON file. They cover changes to signed data, stale evidence, concurrent writers, interrupted publication, read-only credentials, encoding and the fixture checks. To run the regression tests separately, use `python -B -m unittest discover -s tests -v` and `python -B spec/examples/test_rules.py -v`.

[Recorder v0.1](README.md) · [Verification rules](../../spec/verification.md) · [Annotated journals](../../spec/examples/README.md)
