# ![MCP Handoff Ledger. A black box for agent operations.](assets/covers/between-hands.jpg)

A release worker registers a build in SQLite, then crashes. By the time the next engineer takes over, the Git release channel points to a newer build. The registry row is still there. To find out whether this build went live, the engineer checks the channel's reflog.

MCP Handoff Ledger puts that evidence in a file you can hand to the next shift. It contains the original plan, the effects the plan calls for and the observations each source signed. You can check the file offline or collect fresh observations over MCP (Model Context Protocol).

A plan lists the effects an operation must produce. A receipt is one signed observation of one effect. Two digests pin a handoff: the plan digest says which plan and observer keys to trust, and the snapshot digest says exactly which receipts were handed over.

## Try the release example

From the checkout, with Python 3.11 or later:

```sh
python -m pip install .
handoff-ledger example before
handoff-ledger example after
```

These commands read two cases captured on a local Git and SQLite test rig. The worker stopped just before it switched the channel in the first run, and just after the switch in the second.

| What the receiving engineer can check | [Before the switch](flightrecord/samples/before.json) | [After the switch](flightrecord/samples/after.json) |
| --- | --- | --- |
| Registry entry for the requested build | Present | Present |
| Git reflog entry for this activation | No match found | Matching entry found |
| Revision on the channel when checked | A newer build | A newer build |
| Case status | `open` | `effects_confirmed` |

A missing reflog entry leaves the first case open. Git history can expire. A source that counts its own records can report an effect as `repeated`. A source that cannot is able to say only that it occurred at least once; the [bridge example](docs/cases.md#a-source-with-no-witness-of-its-own) shows both.

![The release channel's reflog contains a matching entry only in the second run.](assets/diagrams/release-reflog.png)

## Hand a case to the next shift

![The sender pins the plan and collects signed Git and SQLite observations. The recipient verifies the receipts offline against trusted digests.](assets/diagrams/case-handoff.png)

The owner gives the recipient a trusted digest of the plan. To check exactly which receipts were handed over, the recipient also needs a snapshot digest obtained separately. Each signature identifies the observer that reported a fact. The underlying service still decides who may change its state.

In the local custody queue, the outgoing engineer offers a specific revision of the case. They keep responsibility until the next engineer accepts. If another receipt comes in first, the offer expires and the recipient can review the new evidence. The queue is a local SQLite file: actor names are labels and are not authenticated.

To run the handoff yourself, install Git and the optional MCP dependencies:

```sh
python -m pip install ".[mcp]"
python examples/case_handoff.py --mcp
```

The demo prints a path to an HTML queue. In the directory beside it you'll find the recipient's files, the replay reports and the SQLite custody history. The demo creates its own local identities and keys. The MCP SDK logs each request to stderr while it runs.

## Guides

- To connect a source, start with the [profile and signing example](docs/cases.md#integrate-a-source) and the [connection worksheet](docs/cases.md#connection-worksheet). The [MCP guide](docs/cases.md#real-transports-and-reproducible-measurement) covers the stdio provider.
- To take over a case, follow the [shift queue walkthrough](docs/cases.md#give-the-next-shift-the-case). For CI, see the [exit codes](docs/cases.md#first-use).
- For a file reader, use the [case schema](flightrecord/case.schema.json) and [verification rules](docs/cases.md#decision-and-interchange-rules). For an older journal, use the [v0.1 quickstart](docs/quickstart.md) or [import it](docs/cases.md#read-a-v01-recording).
- To reproduce the recorder measurements, see the [13 cases](docs/acceptance.md). The [design notes](docs/product/design.md) explain the scope of the experiment.

The Git and SQLite providers ship with this project. Results here cover the named local sources, test data and observation windows.

## Names

The project and the installed package are called MCP Handoff Ledger (`mcp-handoff-ledger`), and the command is `handoff-ledger`. The file format it reads and writes is called Flight Record: case files carry `flight-record/case-1` and the Python module is `flightrecord`.

## License

Apache License 2.0. See [LICENSE](LICENSE).
