# How to read the project catalogue

The December 1, 2026 study began with 358 candidate addresses and obtained 335 distinct README snapshots. The selected catalogue has 300 repositories in 16 areas, under 249 GitHub owner accounts. An account can own several projects. [Selection record](selection.json) · [Browse the catalogue](catalog.md) · [Download the data](catalog.json)

The sample was chosen to compare infrastructure projects, including workflow engines, queues, policy systems, test frameworks and devices. From the original list, 20 addresses exceeded an area's quota, 17 had no available public source under that address, 10 were marked as archived or forks, five fell outside scope, three were aliases and three lacked a captured root README. Accepted areas contain 17 to 20 repositories each. The study favors publicly documented projects on GitHub. It does not estimate market share or customer demand.

Every entry has a commit, a README path, the SHA-256 of its bytes, the Git blob ID and a short description of a user task. At collection time the blob ID and byte length were also checked against GitHub. For Dagster the source was the target of the root README link at the pinned commit.

For each of eight navigation signals, the extractor checked README lines first and names at the root second. The JSON contains the expressions and exact locators; the Markdown catalogue links to their targets. A test badge counts as a verification signal. It says nothing about whether those tests passed. A missing match can mean the project keeps its guides elsewhere.

| Navigation signal | Repositories |
| --- | ---: |
| Participation | 289 |
| Getting started | 253 |
| Distribution | 244 |
| Verification | 233 |
| Examples | 214 |
| Changes | 180 |
| API | 141 |
| Operations | 104 |

The 1,658 matches describe how readers find their way into projects. The state and recovery claims in the [design notes](design.md) use provider documentation and local measurements.
