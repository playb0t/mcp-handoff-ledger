# Recorder examples

Both files begin with the same [intent](intent.json). A asked for eight hours of recording at 100 Hz on channel `ch-2`. These fixtures use a model clock. The [oracle](expected-observations.json) belongs to the test harness. B does not get to read it.

## The conditional cancellation

In the [race fixture](race-17-18.json), B saw session 17, generation 41 at 07:59:59.910 UTC. A separate history read confirmed that A's operation was active. At 07:59:59.925 B recorded its decision to cancel that session. The original recording completed at 08:00:00.020. Fifteen milliseconds later the technician started session 18, generation 42 on the same channel.

The registrar checked B's command at 08:00:00.110, 200 ms after the channel observation. B still had permission. Its session precondition failed and the registrar returned a signed refusal. At 08:00:00.155 B learned from the history that session 17 had completed. At 08:00:00.165 the next channel read established that the active session belonged to someone else. The final verdict is `completed / FOREIGN`.

The expected technician samples around the refusal are 7 at .105 and 8 at .115, spaced 10 ms apart. The [fence cases](session-fence-cases.json) also vary the session ID and generation independently.

## A busy channel

In [the blind control](unknown.json), A's request never reached the registrar. The technician started recording at 07:59:59.835. The harness knows both facts. B received only a busy status at 07:59:59.912, so its decision is `unknown / UNKNOWN`. It recorded the missing evidence, sent no write requests and left the case open for a person.

| Expected independent observation | Race | Blind control |
| --- | ---: | ---: |
| B read requests | 4 | 1 |
| B writes sent | 1 | 0 |
| Registrar writes rejected / applied | 1 / 0 | 0 / 0 |
| Technician's sample indices inside the window | 0 through 14 | 0 through 11 |

From this directory, run `python check_examples.py` and `python test_rules.py -v` after installing the repository requirements. The first command replays the verdicts before opening the oracle. For a live measurement, run `python recorder-v0.1/run.py` from the repository root. [Verification rules](../verification.md)
