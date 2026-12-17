# Keep it running

You have observers signing and cases moving between people. This page is about the files behind that: what each one is for, what happens when it is lost, and what to do before an upgrade.

| File | Who keeps it | If it is lost |
| --- | --- | --- |
| observer key (`observer.pem`) | the observer | no new receipts under this plan; the old ones can still be checked |
| collector key (`collector.pem`) | the collector | no new request notes under this plan; a receipt added without one is marked |
| observer state (`--state`) | the observer | the next receipt starts a new run and the case shows `restart` |
| plan digest | the recipient | the case cannot be reviewed until the owner gives it again |
| queue database (`--db`) | the shift | who held which case is gone; the cases can be imported again |

## Keys

`keygen` writes an Ed25519 private key without a password. On Linux the file is created with mode 0600, so only its owner can read it. On Windows it inherits the permissions of its folder.

The public key is part of the plan, and the plan digest covers it. There is no way to replace or revoke a key inside a plan:

- **A key is lost.** Write a new plan with a new key. That gives a new digest and a new case.
- **A key may be in other hands.** Whoever holds it can sign receipts as that observer. Stop accepting the plan, issue a new one, and tell the recipients which digest is out of use. The tool has no list of withdrawn digests. Cases signed before that keep passing review, and their dates do not separate good receipts from forged ones, because the holder of the key writes the dates. Read the sources again under the new plan.

Use one key per observer. Numbered receipts are counted per key, so two observers with one key get in each other's way.

## State files

The state file holds the observer's last number and the digest of its last receipt. The observer replaces it after every receipt.

Do not restore an old copy. The observer would give out a number a second time, and the case would show `fork`. Starting without a state file gives `restart`, which is easier to explain. Both send the case to `needs_review`, so put the state file on storage that survives the job.

## The queue

The queue is one SQLite file, made for one machine; sharing it over a network drive has not been tested. Back it up like any other database file, while nobody writes to it. Export the cases you want to keep independently of it:

```sh
handoff-ledger queue --db shift.sqlite export after_activation --out onward.json
```

An exported case reviews anywhere. The custody history does not travel with it.

## Upgrades

Upgrade the people who read before the people who write. Files written by older versions stay readable, with the outcomes and the status they had. An older version refuses a file that uses something it does not know:

| A case that uses | Needs version |
| --- | --- |
| `rules` in its plan, as every plan made with `init` does since 0.4.0 | 0.4.0 |
| `history_coverage` | 0.5.0 |
| `history-absence-v1` | 0.6.0 |

Scripts that read the JSON report should ignore fields they do not know. New versions add some.

## Sizes

A case file may hold up to 16 MiB, 1,024 effects, 10,000 receipts and 10,000 request notes. [Case file](reference/case-file.md#limits) has the rest.
