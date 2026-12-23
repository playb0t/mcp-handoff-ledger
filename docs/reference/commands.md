# Commands

Everything goes through one command, `handoff-ledger`. This page lists its subcommands, their options, the exit codes and the messages you may meet.

| Command | What it does |
| --- | --- |
| [`example`](#example) | reviews a bundled case |
| [`keygen`](#keygen) | creates a key for an observer or a collector |
| [`init`](#init) | turns a plan into an empty case |
| [`attest`](#attest) | signs a reading you wrote to a file |
| [`provider`](#provider) | runs an observer that answers over MCP |
| [`collect`](#collect) | asks an observer and adds its receipt to a case |
| [`merge`](#merge) | joins several copies of one case |
| [`review`](#review) | checks a case and prints the answers |
| [`reconcile`](../decision/README.md) | evaluates a separate Decision Reconciliation v0.1 document (experimental) |
| [`serve`](#serve) | offers a case to an MCP client, read-only |
| [`queue`](#queue) | keeps track of who holds which case |

Three things hold everywhere:

- `--anchor` takes the plan digest, the one the owner gave you by another route.
- `--out` never overwrites a file. `init`, `attest`, `collect`, `merge` and `queue export` print both digests as JSON when they succeed: `{"anchor": "sha256:…", "snapshot": "sha256:…"}`. `anchor` is the plan digest.
- Times are UTC and end in `Z`, as in `2026-12-16T10:00:00Z`.

`handoff-ledger --version` prints the version. Each subcommand has `--help`. `python -m flightrecord` is the same command.

## example

```text
handoff-ledger example {before,after,before-0.3,after-0.3} [--out CASE] [--json]
```

Reviews a case that ships with the package, with the digests and the review time that ship with it. The `-0.3` pair shows the same two situations as version 0.3.0 wrote them.

| Option | Meaning |
| --- | --- |
| `--out CASE` | also save the case file |
| `--json` | print the [report](report.md) as JSON, with the plan digest added as `anchor` |

## keygen

```text
handoff-ledger keygen --out KEY
```

Writes a new Ed25519 private key to `KEY`, without a password, and prints the public key as 43 characters of base64url. The printed line goes into the plan.

## init

```text
handoff-ledger init PLAN --out CASE
```

Checks a plan and writes a case without receipts. A plan has to carry `"rules": "flight-record/rules-2"` and a `witness` on every profile. [Case file](case-file.md#plan) lists the fields.

## attest

```text
handoff-ledger attest CASE OBSERVATION --effect EFFECT --observer NAME --key KEY --anchor PLAN_DIGEST --out CASE [--at TIME]
```

Signs the reading in the file `OBSERVATION` and writes a new case that contains it. It needs no MCP extra. The receipt carries no number, so a plan that names a collector marks it `unchained`.

| Option | Meaning |
| --- | --- |
| `--effect EFFECT` | the effect the reading is about |
| `--observer NAME` | the observer's name in the effect's profile |
| `--key KEY` | that observer's private key |
| `--at TIME` | when the receipt became available; now, unless you say otherwise |

[Observation](case-file.md#observation) shows the file it expects.

## provider

```text
handoff-ledger provider CASE --anchor PLAN_DIGEST --effect EFFECT --kind {command,sqlite,git} --key KEY [options] [-- PROGRAM ARG ...]
```

Starts an MCP server on standard input and output with one tool, `observe_effect`. Each call reads the source once and returns one signed receipt. The case file is used for its plan only. Normally you do not start it yourself: the line goes after the `--` of `collect`. Needs the MCP extra.

| Option | Meaning |
| --- | --- |
| `--kind command` | run the program after `--` as the [reader](../connect-a-source.md#6-write-the-reader) |
| `--kind sqlite` | look up the operation in a table `releases(operation TEXT PRIMARY KEY, artifact TEXT)` |
| `--kind git` | read where a branch points |
| `--observer NAME` | with `command`: the observer's name in your profile |
| `--source PATH` | the database or the repository; with `command` it is optional and only keeps the state file away from the source |
| `--history` | with `git`: also search the branch's reflog for the operation |
| `--state FILE` | number the receipts and keep the last number in this file; it has to be outside the source |

`sqlite` and `git` work with the profiles of the bundled release example and no others, [`flightrecord/release.py`](../../flightrecord/release.py) defines both:

| Kind | Observer | Outcomes | Fields of the subject |
| --- | --- | --- | --- |
| `sqlite` | `registry-reader` | `row_matches`, `unresolved` | `operation`, `artifact`, `registry` |
| `git` | `channel-reader` | `activation_recorded`, `unresolved` | `operation`, `artifact`, `repository`, and `channel` as a full name such as `refs/heads/release` |

With `--history` the Git observer looks for a reflog entry that set the branch to `artifact` with `operation` as its message, and it trusts whoever can write that reflog. For a source laid out differently, write a reader.

## collect

```text
handoff-ledger collect --bundle CASE --anchor PLAN_DIGEST --effect EFFECT --out CASE [--collector NAME --collector-key KEY] [--observer NAME] -- PROGRAM ARG ...
```

Starts the program after `--`, asks it for one reading of the effect, checks the receipt and writes a new case with it. Needs the MCP extra.

| Option | Meaning |
| --- | --- |
| `--bundle CASE` | the case to add to |
| `--collector NAME`, `--collector-key KEY` | ask as this collector: send a challenge and sign a note of the request; given together |
| `--observer NAME` | with a collector: whom to ask when the profile names several observers |

Without a collector, a failed request writes nothing. With one, the new case is written either way once the request has started: after a failure it holds the note of the unanswered request, and the exit code is 1.

## merge

```text
handoff-ledger merge CASE [CASE ...] --anchor PLAN_DIGEST --out CASE
```

Joins the receipts and request notes of several copies of one case. All of them have to carry the same plan. The order of the files does not change the resulting set, and a receipt that is in two copies is kept once.

## review

```text
handoff-ledger review CASE --anchor PLAN_DIGEST [--snapshot SNAPSHOT_DIGEST] [--at TIME] [--json] [--require-complete | --require-ruled-out EFFECT]
```

Checks the file and prints an answer for every effect. Works offline and changes nothing.

| Option | Meaning |
| --- | --- |
| `--snapshot SNAPSHOT_DIGEST` | refuse any file but the one with this digest |
| `--at TIME` | review as of this moment: receipts that became available later do not count towards the effects, and states are judged at that time. Marks are still worked out over the whole file, and a request note dated more than 5 seconds later gets a `time` mark |
| `--json` | print the [report](report.md) as JSON |
| `--require-complete` | exit with 3 unless the status is `effects_confirmed`; [misleading for an event you want to rule out](../rule-out-an-event.md#read-the-effect-not-the-status) |
| `--require-ruled-out EFFECT` | exit with 3 unless this effect is `ruled_out`, every observer who looked ruled it out over the whole window in its latest check, and there is no mark, no history gap for it and no receipt about it dated after the review; needs `--snapshot` and an effect with `history-absence-v1` |

## serve

```text
handoff-ledger serve CASE --anchor PLAN_DIGEST [--snapshot SNAPSHOT_DIGEST]
```

Loads and checks one case, then offers the tools `case_manifest`, `review_case` and `get_receipt` over MCP on standard input and output. [Use a case in automation](../use-in-automation.md#let-an-mcp-client-read-a-case) describes them. Needs the MCP extra.

## queue

```text
handoff-ledger queue --db FILE ACTION ...
```

`--db` names the SQLite file that holds the queue. `import` creates it when it is missing; the other actions need it to exist.

| Action | What it does |
| --- | --- |
| `import CASE --anchor PLAN_DIGEST [--snapshot SNAPSHOT_DIGEST]` | adds a case, owned by the plan's steward, or adds new receipts and request notes to a case it already holds; new evidence raises the revision and withdraws an open offer |
| `list [--owner NAME] [--at TIME] [--html FILE]` | prints the cases as JSON, the ones that need a person first; `--owner` keeps those owned by or offered to that name; `--html` writes a page instead |
| `offer ID --revision N --actor NAME --to NAME` | the owner offers the case to somebody |
| `accept ID --revision N --actor NAME` | the person it was offered to takes it |
| `history ID` | prints every change of hands and of evidence, with the snapshot digest at that moment |
| `export ID --out CASE` | writes the case file back out |

`--revision` is the number you last saw. If the case has changed since, the command refuses.

## Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Done. For `review`: the file was checked, whatever the status. |
| 1 | Refused: the evidence, the plan or the request does not hold up. With `collect --collector`: the request went unanswered, and the note is in the output file. |
| 2 | Could not run: a missing file, a missing extra, an output name that is already taken, wrong options, or a missing program after the `--` of a `collect` without a collector. |
| 3 | `review --require-complete`: the status is not `effects_confirmed`. `review --require-ruled-out`: the event is not ruled out, and standard error says why. |

Refusals go to standard error and begin with `handoff-ledger:`. Wrong options print the usage instead, and `collect` also shows the observer's own output.

## When a command refuses

### The file does not match what you hold

| Message | What happened | What to do |
| --- | --- | --- |
| `plan differs from trusted anchor` | The plan in the file is not the one your digest belongs to. | Ask the owner which plan is current. Do not take the digest from the file. |
| `snapshot differs from retained digest` | The file holds other receipts than the one the digest was taken from, or holds them in another order. | Ask the sender for the file again, or for the digest of this version. |
| `invalid observer signature`, `invalid collector signature` | Something signed was changed afterwards, or signed with another key. | Do not use the file. Ask for the original. |
| `receipt belongs to another plan or format`, `request note belongs to another plan or format` | The receipt was signed under another plan. | Ask for a new reading under this plan. Receipts cannot move between plans. |
| `observer outside profile`, `request note from a collector outside the plan` | The signer is not named in the plan for this effect. | As above. |
| `duplicate observation`, `duplicate request note` | The same signed entry is in the file twice. | Ask for the original. From `attest` it means that this reading is already in the case. |

### The file cannot be read

| Message | What happened | What to do |
| --- | --- | --- |
| `Expecting value: …` and other JSON messages | The file is cut off or is not JSON. | Copy it again. |
| `Unexpected UTF-8 BOM …`, `'utf-8' codec can't decode …` | The file is not plain UTF-8. | Save it as UTF-8 without a byte order mark. |
| `unexpected or missing fields: …` | The line lists the fields that belong there. One is missing, or there is one too many. | Check that you passed a case and not a plan. If the sender uses a newer version, upgrade. |
| `unsupported case format`, `unknown rules edition`, `invalid effect requirement` | The file uses something this version does not know, or a word is misspelled. | Compare versions with the sender. |
| `case JSON admits integers only` | There is a number with a decimal point. | Write it as text. |
| `duplicate or non-ASCII field name` | A name appears twice in one object, or has letters outside ASCII. | Correct it. |
| `case input exceeds 16 MiB`, `canonical snapshot exceeds size limit` | The file is too large. | Split the work into several cases. |

### A plan is refused

| Message | What to do |
| --- | --- |
| `a new plan carries "rules": …` | Add `"rules": "flight-record/rules-2"`, and a `witness` to every profile. |
| `profile … declares no witness class`, `invalid witness class` | Use `independent`, `actor` or `caller`. |
| `invalid outcome mapping` | Map every code to `confirmed`, `repeated`, `ruled_out`, `pending` or `unknown`. |
| `invalid resource mapping` | Map every reading to `matches`, `different` or `unknown`. |
| `inapplicable resource must have null freshness`, `invalid resource freshness window` | With `"resources": null`, `fresh_for_ms` is `null` too. Otherwise it is a whole number of milliseconds, up to a year. |
| `duplicate effect or unknown profile` | Give each effect its own `id`, and check the name of its `profile`. |
| `a state requirement needs a profile with a resource dimension` | `"requires": "state"` needs a profile with `resources`. |
| `invalid history-absence subject` | `request_binding` has to be a `sha256:` digest, and `start` has to be before `end`. |
| `history absence needs a witness capable of observing history` | Use an `actor` or `independent` witness. |
| `incorrect encoded key or signature`, `invalid base64url` | Copy the public key again, all 43 characters that `keygen` printed. |
| `invalid identifier` | Names use ASCII letters, digits and `_ . / : -`, begin with a letter or a digit and have at most 128 characters. |
| `expected nonempty printable text`, `expected nonempty printable text for '…'` | The value is a number, is empty, contains a line break or is longer than 1,024 characters. Write it as one line of text. |

### A reading cannot be signed

`attest` shows these messages, except the second one about keys, which `provider` prints. Behind `collect` most of them appear only as a failed observer.

| Message | What to do |
| --- | --- |
| `unknown native outcome`, `unknown native resource state` | The reader used a code that the profile does not map. Fix the reader, or write a new plan. |
| `receipt subject or effect mismatch` | The effect is not in the plan, or the subject in the observation differs from the one in the plan. |
| `signing key differs from authorized observer`, `the key is not that observer's key in the plan` | Use the key whose public half is in the plan. For the second message, also check the name after `--observer`. |
| `outcome observation follows receipt`, `resource observation follows receipt` | The reading is dated later than the receipt. Check the clock, and that the times are UTC. |
| `expected an RFC 3339 UTC timestamp ending in Z` | Write times as `2026-12-16T10:00:00Z`. |
| `resource is inapplicable to this profile` | The profile has `"resources": null`. Set both `resource` and `resource_at` to `null`; a reader leaves both out. |
| `history absence needs complete coverage of the bound window` | The reader says "no" without having covered the window. Map a partial search to `unknown`. |
| `history coverage required for a non-positive observation` | Under `history-absence-v1` every answer except a found event needs `history_coverage`. |
| `invalid history coverage time`, `history proof interval outside its window`, `invalid history proof`, `invalid history coverage status` | Check the [coverage fields](case-file.md#history-coverage): the window ends before the check, and the intervals lie inside it. |
| `history coverage needs a current plan and an actor or independent witness` | A `caller` cannot report coverage. |

### Asking an observer fails

| Message | What to do |
| --- | --- |
| `provider failed: …`, `request unanswered (…)` | The two beginnings of one message: without a collector and with one. What follows is the reason. |
| `Connection closed` | The observer stopped before it answered. The line above says why. |
| `provider returned an error: …` | The reading failed, and the rest of the line says how. Run the reader by hand and compare what it prints with the profile: every code has to be mapped, and `resource` has to be there when the profile has `resources`. |
| `provider returned no structured receipt` | The program after `--` has a tool named `observe_effect` that returns something else. |
| `provider did not answer this request` | The receipt does not carry the collector's challenge. Start the provider with `--state`. If it already has one, its observer is not the one you asked for. |
| `provider has no observe_effect tool` | The program after `--` is another MCP server. |
| `provider returned a receipt stamped before this request` | The two clocks differ by more than 5 seconds. |
| `collector is not named in the plan`, `collector key differs from the plan` | Use the name and the key from `collectors`. |
| `give --collector and --collector-key together` | Add the missing one. |
| `name the observer: the profile lists several`, `name the observer of your profile with --observer` | Add `--observer NAME`. |
| `native observer profile or key differs` | Check that `--key` is the key named in the profile. `--kind sqlite` and `--kind git` accept only their own profiles; use `--kind command` for yours. |
| `observer state belongs to another plan or observer` | Use one state file per plan and observer. |
| `observer state is damaged`; from a provider also `Expecting value: …` | Move the state file away. The next receipt starts a new run and leaves a `restart` mark. |
| `observer state must live outside the observed source` | Put the state file in another folder. |

### A gate cannot answer

| Message | What to do |
| --- | --- |
| `--require-ruled-out needs --snapshot: …` | Add the snapshot digest you got from whoever made the last reading. |
| `only an effect with history-absence-v1 can be ruled out over a window` | The plan asks about this effect in another way. Use `--require-complete`, or write a plan with that requirement. |
| `effect outside plan` | Check the name of the effect. |

### The queue refuses

| Message | What to do |
| --- | --- |
| `case changed; review its current revision` | Somebody acted on the case, or new evidence arrived. Run `list`, look again and use the new revision. New evidence also withdraws an offer; ask the owner to make it again. |
| `owner or destination mismatch` | Only the current owner can offer a case, and only to somebody else. |
| `no matching offer for this recipient` | No offer to that name is open. It was never made, or new evidence withdrew it. Ask the owner to make it again. |
| `case ID is already bound to another plan` | The queue holds another case with this `id`. Use another database, or give the new plan its own `id`. |
| `case not in queue` | Check the `id` with `list`. |

### It could not run

| Message | What to do |
| --- | --- |
| `refusing to overwrite existing file: …` | Choose a new name for the output. |
| `no such folder for the output: …` | Create the folder first. |
| `No such file or directory`, `unable to open database file` | Check the path. |
| `install the MCP extra: …` | The form in the message works in a checkout only. Otherwise use the line in [Connect a source](../connect-a-source.md). |
