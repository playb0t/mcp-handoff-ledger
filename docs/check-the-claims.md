# Check the claims

You do not have to take these pages at their word. Every statement about what the tool catches comes from a command you can run. Work from a checkout:

```sh
git clone https://github.com/playb0t/mcp-handoff-ledger.git
cd mcp-handoff-ledger
python -m pip install ".[mcp,test]"
```

| Claim | Command | What you should see |
| --- | --- | --- |
| The rules behave as described | `python -B -m unittest discover -s tests` | `OK` after 133 tests |
| Six things an observer can do to its own receipts leave a mark or are refused | `python -B tests/tamper_table.py` | `acts 1 to 6 marked: 6 of 6`, and two changes made to the source beforehand that stay unmarked |
| The tests notice when a rule is broken | `python -B tests/mutation_check.py` | `killed` equals the number of mutants, `survived: 0`. It breaks 93 rules one at a time and takes a few minutes. |
| A page that ended early does not rule an event out | `python -B examples/log_window.py` | `unknown` for both logs on the short page |
| A repeat is visible to the party that counts and invisible to the caller | `python -B examples/bridge_retry.py` | `repeated` in one row, `acknowledged` in the rows with `witness: caller` |
| A revocation that only deletes its own record is caught by asking for the state | `python -B examples/revoked_access.py` | `ruled_out` in the third row |
| A stored grant that was issued to another registration is caught by the store, not by the caller | `python -B examples/stale_grant.py` | `ruled_out` in the first row |
| A case survives a crash, a handoff and a transfer over MCP | `python -B examples/case_handoff.py --mcp` | `open` for the first case, `effects_confirmed` for the second, and the path of an HTML queue |

The scripts under `examples/` end with exit code 1 when a result differs from the expected one. They use local files and made-up data, create their own keys and need no network.

`tamper_table.py` also runs against an older checkout: `python tests/tamper_table.py PATH`. Version 0.3.0 marks 1 of the 6 acts.

## Check the release

Each release carries the checksums of its files and a signature over them, made with the key that signs the commits. Download all files of the [release](https://github.com/playb0t/mcp-handoff-ledger/releases) into one folder and check them there, in a shell that has `sha256sum` and `ssh-keygen`:

```sh
sha256sum -c SHA256SUMS
python -c "import json, urllib.request as u; [print('playb0t', k['key']) for k in json.load(u.urlopen('https://api.github.com/users/playb0t/ssh_signing_keys'))]" > signers
ssh-keygen -Y verify -f signers -I playb0t -n mcp-handoff-ledger-release -s SHA256SUMS.sig < SHA256SUMS
```

The second line fetches the public signing key of the account `playb0t` from GitHub. Release and key come from the same account, so this shows that the files are the ones that account signed, and no more. The last line should answer:

```text
Good "mcp-handoff-ledger-release" signature for playb0t with ED25519 key SHA256:gEE0v6g+62CcBhZ4QtGFgZsoIvSEBcjiisRybDUuuf8
```
