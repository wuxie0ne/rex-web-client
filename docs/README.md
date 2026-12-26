# Portico documentation

[Home](../README.md) · [Product direction](direction.md) · [Design decisions](decisions.md) · [Contributing](../CONTRIBUTING.md)

The **browser** is where you work. The **gateway** is the address you visit. The **execution host** is where commands run and paths resolve. A workspace can bring views from several hosts into one tab.

## Get connected

Start with [one machine](setup.md#start-locally). Once you can open a shell, choose which side of the connection you want to extend.

| I want to… | Guide |
| --- | --- |
| Sign in, configure the gateway or recover access | [Setup and access](setup.md) |
| Visit the same gateway from a second device | [Private browser access](setup.md#private-https-for-ade-web) |
| Install, update or restart the browser-facing service | [Gateway operations](gateway.md) |
| Add a machine, manage invitations or check which processes survive a restart | [Execution hosts](host.md) |
| Connect through an existing SSH alias | [OpenSSH socket forwarding](ssh.md) |

## Work across devices

Follow the [workspace guide](guide.md) to open a terminal, switch sessions, arrange panes and [continue on a phone](guide.md#check-progress-and-reply-on-a-phone).

| When you need to… | Read |
| --- | --- |
| Recover after a network interruption or automatic lock | [Recovery and access](guide.md#recover-after-a-disconnection) |
| Find a session, use commands or change key bindings | [Quick switch](guide.md#switch-sessions-and-run-commands) |
| Type, paste, inspect terminal history or diagnose a slow connection | [Terminal input and display](terminal.md) |
| Inspect a change, edit a file or copy between machines | [Files and Git](files.md) |
| Track a goal, run checks and review a result | [Tasks](tasks.md) |
| Configure a local agent program and manage conversations and approvals | [Optional agents](agents.md) |

## Understand and change Portico

1. Start with [product priorities](direction.md) and [the reasons behind major choices](decisions.md).
2. Trace ownership and failure boundaries in the [architecture](architecture.md). Follow its subsystem links for implementation details or read the [protocol](protocol.md) for the gateway and host contract.
3. Use the [contributor guide](../CONTRIBUTING.md) to find the code, the [testing guide](testing.md) to choose a check and the [measurements](results.md) to compare behavior.
4. Keep [maintainer instructions](../AGENTS.md) short. Put durable reasoning in the appropriate design document and routine changes in Git.
