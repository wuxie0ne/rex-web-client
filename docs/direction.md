# Product direction

[Documentation](README.md) · [Design decisions](decisions.md) · [Architecture](architecture.md)

Portico helps one person pick up development work from any trusted device with a connected browser. The work can span machines, terminals and AI agents. A shell on a single machine is enough to get started.

## The experience to protect

Imagine a build running on a remote machine while you edit on a laptop. Leave the desk, check progress from a phone and answer a question. Back on the laptop, the original panes should still point to the right hosts, the build should still be running if its process is alive, and typing should go exactly where you expect.

This is the test for a new feature. Which part of that trip becomes easier, faster or safer? What does the change cost someone who only wants to open a shell?

## Priorities

| Priority | What success looks like |
| --- | --- |
| Reach the right machine | One browser address reaches local and remote execution accounts. Host, directory and target are visible before a consequential action. A failing host does not obscure healthy ones. |
| Trust the terminal | Typing, composition, copying and full-screen applications remain predictable. Switching, resizing and reconnecting preserve the target. Uncertain input is never replayed. |
| Resume work quickly | Local navigation stays responsive on a poor link. Restoring a view avoids duplicate launches. The user can distinguish pending, failed and unconfirmed work. |
| Keep the workspace lightweight | Common actions need few steps and work without a model, a repository or a task. Loading an editor, opening a review or configuring an agent is a deliberate choice. |

The primary surface is an ordinary desktop browser. Give it full keyboard navigation, simultaneous panes and precise editing. On a 6–7 inch phone, prioritize progress, target switching, short replies and approvals. Preserve the desktop arrangement. Reuse controls where they fit and leave precision work to a larger screen.

## Scope today

Terminals and multi-machine continuity take priority over breadth of tooling. A file tree, lightweight edits, diffs and checks help answer questions about running work. A general IDE extension platform, a parallel phone UI and a second set of project-management features would each need evidence that they improve the everyday workflow enough to justify their cost.

AI tools are optional participants. Keep existing [terminal and managed agent workflows](agents.md) reliable, preserve permission boundaries and protect drafts. Expanding agent orchestration is **deferred**. The product must remain useful without an agent service, model subscription or credentials. ADE means *Agentic Development Environment* and remains in host names and commands.

## Questions worth testing

- **Time to resume.** When a link stalls during a transfer, how long until the focused terminal displays correct output again? Measure recovery, queued input and resource use alongside throughput.
- **Machine identity.** Can a returning host or a new process with the same label ever inherit a pending action intended for its predecessor? Exercise this with separate disposable hosts and interrupted operations.
- **Small-screen continuity.** Can someone find a blocked target, reply once and return to their desktop without displacing the active pane or losing a draft? Verify on real touch devices as well as simulated viewports.
- **Review continuity.** When a file changes while a user reads a diff, can they return to the original passage or see why it is stale? Avoid presenting a plausible line number for the wrong revision.

These are evaluation questions. Confirm a product commitment here when it changes priorities. Decisions about retaining conversation transcripts, storing SSH credentials or delegating across hosts remain open. Each changes what data Portico holds or who can act and needs an explicit user decision.

For a proposed change, compare the same user task before and after. Keep the smallest implementation that measurably helps. Record constraints and trade-offs in [design decisions](decisions.md), reproducible evidence in [results](results.md), and implementation details alongside the [owning subsystem](architecture.md).
