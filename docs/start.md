# Get started

You will read two bundled cases, then check one the way a recipient does, then damage it and watch the check refuse it. After the install nothing here uses the network.

## Install

You need Python 3.11 or later.

```sh
python -m pip install https://github.com/playb0t/mcp-handoff-ledger/releases/download/v0.7.0/mcp_handoff_ledger-0.7.0-py3-none-any.whl
handoff-ledger --version
```

```text
0.7.0
```

The package is not on PyPI. From a checkout, `python -m pip install .` does the same.

If `pip` answers `externally-managed-environment`, as it does on many Linux systems, work in a virtual environment. Create it with `python3 -m venv .venv`, switch to it with `. .venv/bin/activate`, and repeat the install.

## Read a case that is not finished

A release worker registered a build and then stopped. The next shift has to find out whether that build went live.

```sh
handoff-ledger example before
```

```text
before_activation  open  |  Register the build and activate it on the release channel
Steward: release-engineering    As of: 2026-12-02T04:49:52.742346Z
  register  confirmed  |  resource: not_applicable  |  Build registered  |  witness: actor
  activate  unknown  |  resource: different  |  Build activated at least once  |  witness: actor
  register  its witness cannot report: repeated, ruled_out
  activate  its witness cannot report: repeated, ruled_out
Receipts: numbered
Snapshot: sha256:c28c7b0f9b84dfd2b66b1ec44055c43b04a8f15db77fd8b3077e43c54feb07c7 (independent pin: True)
Plan anchor: sha256:8eb7ef4e4f7567786bd03f877a1541a6c69c212568f900e37824a0f92b89ae91
Pins: shipped with the package; for a real handoff obtain them separately
```

| Part of the output | What it tells you |
| --- | --- |
| `before_activation  open` | The name of the case and its status. `open` means that an effect has no answer yet, or that an observer left a stretch of history uncovered. |
| `register  confirmed` | The observer of the registry found the row for this build. |
| `activate  unknown` | Nobody has shown that the activation happened. |
| `resource: different` | A second, separate answer: at the time of reading, the channel pointed at another build. |
| `witness: actor` | The system that did the work is reading its own record. |
| `its witness cannot report: repeated, ruled_out` | This observer has no words for "it happened twice" or "it did not happen". `unknown` is the most it can say when it finds nothing. |
| `Receipts: numbered` | The signed readings carry numbers, so one taken out of the middle shows. In this case the plan also names a collector, who kept a signed note of every request. |
| `As of` | The time of the review, not the age of the evidence. |
| `Snapshot` and `Plan anchor` | The digests of the whole file and of its plan. `independent pin: True` means the file was compared with a digest you supplied. Whether you got it by an independent route is for you to know. |

## Read the finished one

```sh
handoff-ledger example after
```

This worker stopped a moment later, after the switch. The case is now `effects_confirmed`, and one of the two effects reads differently:

```text
  activate  confirmed  |  resource: different  |  Build activated at least once  |  witness: actor
```

The build went live, and the channel has moved on since. Both are true, and the case keeps them in two columns.

## Check a file you received

Save the finished case and review it as if somebody had sent it to you. Two digests go with the command: `--anchor` takes the digest of the plan, `--snapshot` the digest of the whole file. For a real case you get at least the first one by another route: from a ticket, over the phone, from a repository of your own.

```sh
handoff-ledger example after --out received.json
handoff-ledger review received.json --anchor sha256:7614dd63c0efa50776d270638cff01cc92e57bfaea047afe758d259da481d65d --snapshot sha256:cff96ccfcc29452140c881e9ee87b1e8f2542d1739376b8c52745f4f4f2cb837
```

```text
after_activation  effects_confirmed  |  Register the build and activate it on the release channel
Steward: release-engineering    As of: …
  register  confirmed  |  resource: not_applicable  |  Build registered  |  witness: actor
  activate  confirmed  |  resource: unknown  |  Build activated at least once  |  witness: actor
  register  its witness cannot report: repeated, ruled_out
  activate  its witness cannot report: repeated, ruled_out
Receipts: numbered
Snapshot: sha256:cff96ccfcc29452140c881e9ee87b1e8f2542d1739376b8c52745f4f4f2cb837 (independent pin: True)
```

The verdict is the same, and one value differs: `resource: unknown`. The channel was read on 2 December, and this plan accepts a reading for 60 seconds. An event that happened stays happened. A state has to be read again.

## Watch it refuse

Change one word inside a signed receipt:

```sh
python -c "import json; c = json.load(open('received.json')); c['receipts'][0]['body']['facts']['history'] = 'positive_match'; json.dump(c, open('edited.json', 'w'))"
handoff-ledger review edited.json --anchor sha256:7614dd63c0efa50776d270638cff01cc92e57bfaea047afe758d259da481d65d
```

```text
handoff-ledger: invalid observer signature
```

Take the last receipt out:

```sh
python -c "import json; c = json.load(open('received.json')); c['receipts'].pop(); json.dump(c, open('shorter.json', 'w'))"
handoff-ledger review shorter.json --anchor sha256:7614dd63c0efa50776d270638cff01cc92e57bfaea047afe758d259da481d65d
```

```text
after_activation  needs_review  |  Register the build and activate it on the release channel
Steward: release-engineering    As of: …
  register  confirmed  |  resource: not_applicable  |  Build registered  |  witness: actor
  activate  unknown  |  resource: unknown  |  Build activated at least once  |  witness: actor
  register  its witness cannot report: repeated, ruled_out
  activate  its witness cannot report: repeated, ruled_out
  tape  channel-reader  missing: a receipt the collector accepted is not in the file
Receipts: numbered
Snapshot: … (independent pin: False)
```

The file is still readable, and it says what is wrong with it: the party that asked for the reading had noted its arrival. Somebody who cuts off that last note as well leaves no mark. The digest of the whole file catches both:

```sh
handoff-ledger review shorter.json --anchor sha256:7614dd63c0efa50776d270638cff01cc92e57bfaea047afe758d259da481d65d --snapshot sha256:cff96ccfcc29452140c881e9ee87b1e8f2542d1739376b8c52745f4f4f2cb837
```

```text
handoff-ledger: snapshot differs from retained digest
```

## Where to go next

- The words plan, effect, receipt and witness are defined in [How a case works](concepts.md).
- To act on a case somebody sent you, read [Receive a case](receive-a-case.md).
- To produce cases from your own system, read [Write a plan](write-a-plan.md) and [Connect a source](connect-a-source.md).
