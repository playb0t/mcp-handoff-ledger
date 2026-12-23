# Documentation

Pick the line that describes you.

**Somebody sent you a case file.** Read [Receive a case](receive-a-case.md). If the words are new, [How a case works](concepts.md) defines them in the order you meet them.

**Your agents or jobs should hand over evidence of what they did.** Start with [Get started](start.md), then [Write a plan](write-a-plan.md) and [Connect a source](connect-a-source.md). [Use a case in automation](use-in-automation.md) covers pipelines and agents that act on the result.

**You decide whether to rely on it.** Read [Where a verdict stops](limits.md) first, then [Check the claims](check-the-claims.md).

## Understand

- [Get started](start.md): install, read two bundled cases, see a changed file refused
- [How a case works](concepts.md): the words, one case from end to end, outcomes and statuses
- [Why track the effects separately?](design.md): the reasoning, and what existing tools already cover

## Decision Reconciliation

- [Check fulfillment of decisions](decision/README.md) with the experimental `reconcile` command.

## Do

- [Receive a case](receive-a-case.md): check it, decide, take it over, pass it on
- [Write a plan](write-a-plan.md): which effects, which requirement, which witness
- [Connect a source](connect-a-source.md): from your system's record to a reviewed case
- [Number the receipts](number-receipts.md): make an unanswered request visible
- [Rule out an event](rule-out-an-event.md): "there were no errors" for a window of time
- [Use a case in automation](use-in-automation.md): exit codes, JSON, MCP
- [Keep it running](operate.md): keys, state files, the queue, upgrades

## Look up

- [Commands](reference/commands.md): every command and option, exit codes, refusals and what to do about them
- [Case file](reference/case-file.md): every field, the digests and signatures, size limits
- [Report](reference/report.md): every field of `review --json`, outcomes, statuses, marks

## Decide

- [Where a verdict stops](limits.md): what a review establishes and what it cannot
- [Check the claims](check-the-claims.md): the commands behind the statements on these pages

## The v0.1 recorder

The first version of this project recorded a single operation against a simulated registrar. Its reader still works and its recordings can be imported: [Recorder v0.1](recorder/README.md).

## Not covered

These pages do not describe running an observer on a remote machine, authenticating the people in the custody queue, or connecting an observer that somebody else maintains. The repository holds no tested setup for any of the three. They also do not describe the Python modules behind the command; the scripts under `examples/` show how they are used.
