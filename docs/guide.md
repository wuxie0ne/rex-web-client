# Using Rex Web ADE

[Home](../README.md) · [Setup](setup.md) · [Workspaces](#organize-sessions-in-workspaces) · [Phone](#check-progress-and-reply-on-a-phone) · [Transfers](#file-transfers) · [Editing](#browse-and-edit-files)

## Work in one tab

In an empty workspace, choose **New terminal** or press **Enter**. Use **+** beside a host to pick another machine. A task or repository is optional.

On desktop, split a running terminal to see its host and directory in the new pane. Press **Enter** to start a second terminal there, or choose the host's default directory. If the directory has changed, check the new path and choose again. You can also open a file tree, Git changes or a configured agent on that host. **Agent** lets you review the profile and directory before starting. An empty split starts nothing on its own.

On an independent host or the local Rex host, you can also enter a repository and use the pane's **…** menu to add a companion view.

- Choose **Open file tree in pane**. Use the arrow keys to browse and Enter to expand a folder or open a preview. Markdown, text and images stay read-only. **Open in editor** takes you to Files for editing. You can also open a clean file from the inspector in its own pane.
- To read several files next to a running terminal, turn on **Preview** in that tree or press **Alt+P** while it has focus. Click a file or move with the arrow keys to reuse the preview. Double-click, press **Enter** or choose **Open in pane** to keep one separately. **Esc** in the tree closes its preview. With Preview off, clicking a file opens its own pane as usual.
- To skim files without changing the split, focus a file in the tree and press **Space** or choose **Quick Look**. **↑** and **↓** move through the files already visible in the tree. Press **Space** or **Esc** to return to the current file, or **Enter** to keep it in a pane. Quick Look shows plain source text and images.
- Choose **Open Git changes in pane**. Select a file to see its diff. **Refresh** reads the latest changes. Press **Space** on a working file to skim its current contents while keeping the diff in place. **Preview in pane** opens the working file alongside the diff. Comparisons between two commits keep both endpoints fixed and omit the working file actions. Use [task review](#review-a-task) for comments and checkpoints.
- Start an [agent conversation](agents.md#run-and-review) on an independent host. Review the host, directory and proposed change before approving a tool. Use **Delegate** to send work to another agent or **Allow one delegation** to let the lead assign one task this turn.

A new view uses an empty pane, splits the current pane when space permits, or opens a tab. Each view stays on its original host and path when you switch terminals or change directories. Drag the title to move or swap panes. **Ctrl+Shift+K** finds open views. Use Command in place of Ctrl on macOS. On a phone, use the sidebar to switch views without changing the desktop split.

When you switch tabs, the browser remembers expanded folders, the selected diff, preview settings and reading positions for up to 32 recently hidden resource panes. It reads the current files when you return. These positions stay in the current page and clear on reload or sign-out.

### Inspect without rearranging the tab

On desktop the folder and Git buttons sit beside the split controls, even with the sidebar closed. Click the active button again to return to the pane. The Git button and **Inspect Git changes for current pane** in the command palette always show the working tree for that pane, even after a workspace or task review. To keep changes against a task's starting commit, use [Review changes](#review-a-task) on the task.

With multiple panes or limited space, the inspector floats over the workspace. Its heading identifies the source pane. In a narrow inspector, use **File tree** to return from the reader. Use Left and Right on the inspector tabs to switch between Files, Changes and Details.

Press **Esc** inside the floating inspector to return to the source. Changing panes also dismisses the overlay. The editor keeps its unsaved text. To keep both panes accessible, use the pin button to **Dock beside panes**. Choose **Float over panes** to restore the terminal space. This choice lasts for the current page. **Open in a separate pane** keeps a resource in the workspace on its own host and path.

## Manage development tasks

Open **Tasks** in the sidebar or use the command palette. A task has a goal, an optional primary terminal or ACP conversation and any additional linked panes. They can span hosts. Use **New task** to plan, link existing panes or start a shell, CLI or [ACP conversation](agents.md). You can also choose **Link to a new task** from the terminal menu. Use **Add pane** on an existing task to start a collaborator while keeping the original primary pane.

1. For a new process, check the host, program and absolute working directory. Install and authenticate the CLI on that host first. It starts interactively with the account's normal permissions. Rex Web does not change the agent's approval settings. Only a shell can use a blank directory. **Other program…** accepts an executable and space-separated arguments. Use single or double quotes for spaces. Variables, redirects and pipes are literal. Start a shell for shell syntax. Keep secrets out of arguments. They can appear in the host process list even though the task record omits them.
2. To isolate work on an independent host or the local Rex host, enable **Create a Git worktree on the selected host** and enter a new branch. **Check repository** shows the commit and sibling destination. The original uncommitted changes stay in place. Use a trusted repository. Dependencies are not copied or installed automatically.
3. Choose **Create and start**. An **ACP** profile requires an absolute directory. Check the host and profile before starting. The program can access the host account's files and contact paid services. When the new conversation opens, the goal appears in an unsent draft on this page. A launch can succeed even if the program later fails to initialize. Check the conversation for its status. Closing the dialog does not cancel a submitted launch.
4. **Open terminal** on a new view starts read-only. **Reply** enables input in the selected terminal and opens a draft. **Goal** appends the goal to the primary terminal or conversation's draft. Inspect it before sending, especially in a shell. Use the original CLI's interrupt or exit command to stop work.
5. Press **Alt+I** for the [inbox](#handle-an-interruption). It includes questions, permissions and errors even from unlinked terminals and conversations, plus failed or uncertain checks and tasks ready for review.
6. Use **For review** to flag work or let a completion signal from the primary terminal bring it to your attention. Only you mark a task **Completed**. **Archive** hides it and releases its terminal associations. It keeps every session, branch and file. Restore it under **Archived**. To remove a worktree later, first check the path with `git worktree list`, review its changes and stop its programs. Use `git worktree remove <path>` from another checkout.

Tasks and goals are stored on this Rex Web instance and shared across its logins. Do not store secrets in them. If an edit conflicts, copy your unsaved text before closing the dialog, check the latest task, then reapply your edit. Move between tasks with Up and Down and press Esc to go back.

If an ACP start is unconfirmed, open the task and choose **Find and link conversation**. This checks the original host's receipt and restores the link and checkout baseline. It leaves drafts alone and sends no message. If another task holds the conversation, check that task first. The host can lose receipts after a restart or enough other actions. If the receipt is unavailable, check the directory and session list, then use **Edit** to link the correct pane manually. Starting again can create a second process.

### Handle an interruption

The inbox, **Needs attention** sidebar, Overview badge and page title count the same unsnoozed items. Each task counts once, even when several panes and checks need attention. Each unlinked pane counts separately.

Choose a sidebar row to open a waiting pane or inspect a failed check. When several items need attention in one task, the row opens its inbox details. Pending panes and checks appear before the goal, with questions and permission requests above errors. The primary pane and split layout stay the same.

Use Up and Down to select a row. Press Enter to focus the first action, then Enter again to follow it. **Open conversation** leaves approval to you. **Preview** reads a terminal snapshot without enabling input. **View check result** jumps to the failed or uncertain run.

After you choose **Collect report only** in an [agent conversation](agents.md#delegate-a-review), the lead appears in the inbox when a report arrives. **Review report** opens the first pending report, even after the lead has ended. Opening it leaves the reminder in place. **Mark reviewed** clears that report on every device. Permission requests and errors take priority over reports.

**Snooze 15 min** hides a row in this browser tab for 15 minutes or until the interruption changes. If an agent exits unexpectedly, **Mark as read in this tab** clears its alert here, including after reload. The error remains in Overview and the conversation. Ending an agent yourself leaves the task stage unchanged.

### Work across terminals

A planned task can start a program later. Open the task and choose **Start a terminal or agent**. Use **Add terminal** or **Add pane** to launch another program. Use **Edit → Link more panes** to attach an existing terminal or ACP conversation. If only Rex hosts are available, the field is called **Link more terminals**. Each additional start keeps the earlier terminals and any worktree review bases. When changing the primary terminal, uncheck the previous one to detach it.

- Above the terminal, open **Linked terminals and task actions**. The number counts linked terminals and conversations. Choose a host and session to switch to that block in its own workspace. On a phone this also works across desktop splits. Switches keep the access of an already visible block. Newly opened terminals start read-only.
- On desktop, **Open together** puts two to four linked panes from one workspace in a shared tab. Confirm the move if any are already open. Other panes, processes and drafts stay in place. Switching between different workspaces does not move sessions. To arrange those terminals together, first [move their sessions to one workspace](#organize-sessions-in-workspaces).
- After running checks, use **Add check results to draft** from the same menu in a writable terminal or an editable ACP conversation. It inserts the latest names, destinations and statuses. Review the text before sending. The commands and logs stay out of this summary.

### Keep references with a task

In the pane menu or command palette, choose **Add reference to task…** from a terminal, a selected file in the tree, a preview or an open Git diff. Check the host, path or terminal and the preview. Pick a task and choose **Add reference**. A terminal already linked to a task preselects it. A resource always asks which task to use.

Open **References** in task details and pick an entry to read the original location again. The preview reports whether it still matches. A working diff uses its original base even if HEAD has advanced. A comparison of two commits keeps both endpoints and ignores subsequent edits. A terminal compares at most the last 60 lines of captured output, up to 128 KiB. A running independent terminal supplies only a screen excerpt, which can be shorter or change after a resize. A truncated file or diff compares only the portion shown. If the source disappears, the reference stays available for removal. Removing it leaves the original intact.

Each task can hold 24 references. Signed-in users share the source addresses, comparison bases and fingerprints. The task stores no copy and sends nothing to an agent. Use HTTPS or localhost. If a Git host cannot report the comparison base, update the host first.

### Verify a task on one or more hosts

On desktop, a red **Checks** button opens the recorded failure or uncertain result over your current split. You can also choose a single failed check under **Needs attention**. Read the source host, path and time above the output. Use **Add summary to draft** to append the check name, origin and status to the named terminal or agent. It preserves existing text and leaves out the command and log. The target must already be editable and linked to this task. Esc returns to the pane without resizing the terminal or requesting input.

1. Link a terminal or conversation on each host to the task. Choose **Run check** in the task or in **Linked terminals and task actions** above a linked pane. **Checks** also opens the form when there is no outstanding failure. Enter a short name and the command you want to run. For example, use `mise run test` if the project defines that task and mise is on the server's PATH.
2. Select the destinations and inspect each absolute directory. The initial path comes from the linked terminal's current process. You can change it without moving that terminal. Each checked row runs once with the target account's permissions, in a separate non-login `/bin/sh`. This can modify files in the selected checkout. No files or environment variables are copied between hosts.
3. Choose **Run check**. Rex Web creates a separate terminal per destination and records the exit code on completion. Zero means the command passed. A program that prints success and exits nonzero still fails. An invalid working directory prevents the command from running. Closing the dialog or browser leaves the checks running. Reopen the task to pick up results after a disconnect.
4. **View output** shows up to 60 recent lines. You can refresh or download the available output. A running independent terminal offers a screen excerpt. After exit you can also retrieve the retained history. **Open terminal** follows a running check. **Stop check** terminates its terminal and discards that output. After completion, **Close output** removes the retained terminal while preserving the result. These actions ask for confirmation and leave sibling blocks alone.
5. The latest run for each name, host and directory appears first. Expand **History** for earlier runs. Failed and uncertain checks enter the inbox. Choose **Mark as read** to acknowledge one, or fix the issue and open **Run again…** for that destination. For an unconfirmed launch, inspect the named session before retrying. A new request can execute the command again.

[Checks on a reviewed commit](agents.md#verify-a-reviewed-commit) also group runs by requesting conversation and commit range. Use **Find terminal** on an unconfirmed launch to look up its receipt. **Open requester** takes you back to the conversation where you can select reports and check the same revision again.

Keep secrets out of commands and output. Commands may be visible to other processes. By default Rex Web stores the name, directory, destination, times and result. To reuse a command across devices, explicitly save it on submission. **Rerun…** opens an editable form. **Forget command** removes that run's saved command from the shared record. The host retains its own output until you close the check terminal. Results describe past runs, with no guarantee that files have remained unchanged.

### Review a task

Select **Review changes** on a task's local Rex or independent terminal or ACP conversation. **Current pane** shows uncommitted work against HEAD. **Current workspace** lists repositories with local changes. For a worktree created from a task, **Task base** includes changes already committed by the agent since the starting commit. Select a path to read its combined diff. A rename appears as deletion and addition.

Choose **Open in a separate pane** while viewing **Task base** to keep that comparison beside the terminal. The pane shows **Since** and the starting commit. You can keep a second Git pane for uncommitted work in the same directory. Refresh either pane to read the current checkout. A collaborator's **View changes** also uses the recorded base when its directory matches a linked task worktree. It cannot establish who made a change.

From a task comparison or a fixed two-commit comparison, choose **Open working tree changes in pane** in the pane menu or command palette. This opens or focuses a separate view of uncommitted changes in that checkout. **Previous pane** returns to the original comparison and its selected file.

- Click either line number on an unchanged line to open its current location in Files. Deleted lines have only a previous location. You can comment on them, but the editor cannot open them in the working file.
- Mark a file **Viewed**. Refresh after another edit. An amber dot indicates a newer version. **Compare with last review** compares the current file with the text you marked. **Show full diff** returns to the selected Git base. A tab remembers the latest 32 viewed UTF-8 text files up to 128 KiB each, in memory until reload or sign-out. A refresh of the page retains only the markers. Diffs stop at 256 KiB.
- Click **+** on a line, enter a comment and press Enter. From the keyboard, Tab to a line's **+** button and use Up, Down, Home or End to move between lines. Enter opens the comment field and Esc cancels it. Click the comment count to see the queue, including comments outside the current hunk. A deletion uses the previous version’s line numbers. The queue stays with the original task, host, terminal block and repository in this browser tab.
- You can switch to Files, another patch or a different pane while writing. Return to the same pane and review scope to resume. The page remembers recent reading positions and restores an unfinished comment on the same file version and comparison base. After a rewrite, commit or deletion, expand **Unfinished comments** to copy the text and choose a new line. Press Enter to save a comment to the queue before reloading the page or signing out. Finish editing a queued comment before collecting the review.
- Enable input in the intended terminal and choose **Send review to draft**. Review the draft before submitting it. If the terminal has moved to a different directory, return to the repository first. No comment is submitted automatically.

## Open a terminal

**Input on** and **Input locked** control terminal typing across all hosts, workspaces, tabs and splits on this page. Desktop pages start with input on. Phones start locked. Click the control in the tab bar or phone session list to switch modes. Refreshing retains the page setting. Other pages and devices can change their own settings independently. The switch leaves file editing and agent conversations alone.

Select a terminal from the sidebar, tab strip or quick switcher. Only the focused terminal receives your keys. To watch a particular terminal, use **… → Open read-only**. This exception survives a page refresh. **Enable input** in a protected pane turns on page input and clears that pane's exception. It leaves other protected panes read-only. Locking keeps drafts and cancels pending sends. Keys pressed while locked are discarded.

Multiple devices can type in one terminal. Their keystrokes can interleave. Check the focused terminal before typing. Only one client controls the grid. Locking input leaves the grid unchanged. Use **Terminal details → Release control** to give up control. **After an interrupted connection or detected host restart**, check the last command and select **Enable input** in that pane to continue. Rex Web never replays uncertain input.

On an independent host the pane keeps the last screen while reconnecting. **View draft** lets you copy unsent text or save attached files without enabling input, even after a process exits. If the host no longer lists that terminal, **Retry** checks the same host and terminal ID. **Close view** releases the last screen. **Undo** reopens the same address and restores its draft in this tab. None of these actions starts a shell. A process that exited normally can still show its last output and exit code.

- **Create** a shell with the **+** beside a host. The global **+** and **New terminal** use the last focused host, initially the first available host. Rex Web uses the first unused number across listed hosts, such as **Terminal 1**, and saves that name on the host. The pane header shows the host and working directory. It omits the session name when the active tab already shows it.
- **Reorder sessions** on desktop by dragging a row above or below another on the same host. The insertion line shows where it will land. In the session menu, choose **Move to top**, **Move up** or **Move down**. The host stores the order for all clients. A session's panes move together. New sessions can still appear above a session moved to the top.
- **Find** a session by its saved name, working directory or conversation title. When a recognized agent such as Codex or Pi publishes a title, the first line shows it and the second keeps the folder, program and saved name. The title comes from the foreground program's terminal title or status report and may depend on its settings. Without a title, the first line shows the folder and program as usual. Hover for more detail.
- **Rename** by clicking a pane title or choosing **Rename** in the session menu. Press Enter to save or Esc to cancel. Program titles sent over OSC 0/2 do not rename the session.
- **Independent terminals** have two actions. **×** asks to **End terminal** and removes the PTY after confirmation. Check the target first. There is no undo. Choose **−** or **Hide and keep running** to remove just the view. Reopen the terminal from the host or workspace. Closing the browser leaves it running.
- **On Rex hosts**, **Close view** disconnects a pane and leaves its session running. Select **Undo** or run **Reopen closed view** to restore it read-only. The browser tab remembers up to eight closed views and can recreate a nearby split when there is space. The **Hosts** sidebar also offers read-only shortcuts to recently used terminals that are no longer open.
- **Close session…** on Rex asks for confirmation and briefly keeps the programs available for undo. Choose **Undo** in the message within about 49 seconds. Keep the page and connection open. If the connection fails before confirmation, refresh the list to check the result.
- **Delete session…** on Rex permanently terminates every window and program in the session after confirmation.

### Run a Rex action

On a [configured official Rex host](setup.md#allow-rex-actions), enable input in the intended terminal. Choose **… → Rex actions…** or search for it in the command palette. Confirm the host and session. Expand **Target IDs** for the full block and session identifiers. Select an action and check its configuration source before choosing **Run action**. A chooser expires after one minute.

A server script can start programs, change files and affect other sessions. Inspect the result on the host. Rex Web skips any returned client commands. Closing this dialog cannot cancel an action already sent. If the result is unclear, check the affected sessions before running another action. A script can fail after creating a window.

### Recognize the focused pane

In a split, a terminal shows its host and saved name first. A shared directory can appear after that name when space permits. If a single pane’s tab already shows its name, the header can use that space for the folder and program. Click a terminal title to rename that session. Drag any pane title to move the view.

When two ACP conversations on a host have the same name, a short ID distinguishes them in the sidebar, pane, quick switcher and recipient list. You can search by that ID. Switching to a file or agent never requests terminal input.

### Automatic locking

Open **Settings → Security** and enter whole minutes from 0 to 480. Choose **Save**. Setting either value to 0 disables that timer. The settings stay in this browser. The input timer tracks this page. The screen timer uses activity across all pages sharing the login.

| Default idle time | Effect | How to resume |
| --- | --- | --- |
| 15 minutes | All terminal panes on this page become read-only. Output remains visible. | Select **Enable input** or press Ctrl+Shift+Enter (Command+Shift+Enter on macOS) in the intended pane. |
| 60 minutes | Rex Web hides the workspace and expires this login. | Sign in with a password or fresh one-time code. Check the page input setting before typing. |

Both timers count from your last interaction. Typing, pointer movement, scrolling and touch count. Terminal output, agent progress and reconnects do not. If the screen timer is shorter, the screen locks first. Each login still lasts at most eight hours.

Leave the page open to recover unsent drafts after sign-in. Remote programs keep running. A transfer can stop during locking, so check the destination before retrying. If you use one-time codes, make sure you can obtain another one or [set a password](setup.md#sign-in-and-recovery) before leaving the device.

### Switch sessions and run commands

Open **Settings → Keyboard shortcuts** for the full list. You can also press Ctrl+Shift+P (Command+Shift+P on macOS), search for **Keyboard shortcuts** and press Enter.

Click the shortcut at the right end of the session search field. To open the command palette from a terminal, click the host icon beside the pane title on desktop or tap **… → Command palette** on a phone. Use Ctrl on Windows and Linux or Command on macOS.

| Shortcut | Action |
| --- | --- |
| Ctrl+Shift+K | Find a session by name, workspace, tab name, host, conversation title, folder or program |
| Ctrl+Shift+K then # | [Find a file](#find-a-file-by-name) in the active pane's Git repository |
| Alt+N / Alt+Shift+N | Jump to the next or previous waiting pane |
| Alt+Shift+Arrows / Alt+1–4 | Move focus between split panes in the current tab |
| Alt+Z | Maximize or restore the focused pane |
| Ctrl+Shift+Enter | Enable page input and clear the focused pane’s read-only exception. Pressing it again keeps input enabled and sends no newline. |
| Ctrl+Shift+M | Open or close the docked message composer for a writable pane |
| Ctrl+Shift+P | Run a command in the current workspace |
| Alt+PageUp / Alt+PageDown | Switch to the previous or next terminal tab |
| Alt+Backquote | Return to the previous pane, including an open resource view |
| Ctrl+Shift+Period | Insert paths into a writable terminal |

Type several words to narrow the results. Use the **Programs** tab or prefix the query with `@` for foreground programs. Use **Commands** or `>` for actions. The palette shows commands available for the current pane. Use the arrow keys to select, Enter to open and Esc to cancel. Enter follows the page input setting. Shift+Enter enables page input and opens the selected terminal for typing. Focusing a terminal already on screen keeps its current access. Your browser or desktop may reserve some shortcuts.

![The program filter shows Codex sessions on two example hosts](assets/quick-switch.png)

## Organize sessions in workspaces

A workspace groups related sessions and views across directories and hosts. Its tabs show the views you have open. Each tab can split into up to four panes. For example, keep a web server and its logs side by side in **Development** and a test runner in a second tab. Switch projects and return to the same tab and pane.

![Rex Web with two workspaces, unassigned sessions and a development tab split between a web server and API logs](assets/workspaces.png)

1. In the desktop sidebar, select **Workspaces → New workspace** and enter a name. You can also keep using **Unassigned** without creating any workspaces. **Hosts** shows the original list and its host-specific ordering.
2. Drag a session onto a workspace or choose **… → Move to workspace**. Each session belongs to one workspace. Its open panes move together. The browser where you made the move switches to the destination and shows the moved terminal. A previously closed view opens read-only. If a tab also contains other sessions, those stay in the original workspace. Drag back to **Unassigned** to remove the association.
3. Click a workspace name or use the picker beside the tabs to switch workspaces. The arrow beside a name collapses its session list. Search also matches workspace and tab names. Opening a session jumps to its workspace unless you are filling an empty split. New shells join the current workspace.
4. In **Workspaces**, the line below a session shows its host and, for named or split tabs, its tab. Use **…** on the session to rename, close or delete it.
5. Use **…** on a workspace to rename it, manage browser-local **Layout presets…** or delete it. A preset opens fresh shells in saved directories and restores file trees, Git views, previews and split ratios. It skips agent conversations and stores no commands or credentials. Deleting moves sessions and open tabs to **Unassigned**. It leaves programs running.

All browsers signed in to the same Rex Web instance share workspace names, session membership, tabs, tab order and splits. Hiding a terminal removes it from the shared layout and leaves the session running. Each browser tab keeps its own selection, focus and collapsed groups. If another device removes the selected tab, you may see a different terminal. Check the target before typing.

On upgrade, open your preferred existing browser first. The first nonempty layout saved initializes the service. Other devices load it and keep their previous layout in local storage under `rexLayoutBeforeSync`. An empty new browser does not initialize the service until you start organizing or opening terminals.

Changes sync automatically. If a save fails, keep the tab open while it retries. If another device saved a conflicting layout, the service copy wins. To inspect the previous local layout before closing the tab, look for `rexLayoutConflict` in the browser developer tools under Session Storage. Reapply any missing changes in the UI.

Top and bottom session bars show hosts. Use side navigation for the grouped list.

### Arrange tabs and panes

A terminal, conversation or resource can sit beside any other kind of pane. Opening the same terminal again takes you to its existing view. A Rex session can have several terminal blocks. You can arrange those blocks in different tabs within the same workspace. In that case, labels such as **#1** and **#2 Logs** identify blocks in Rex layout order. You can open an individual block read-only. Closing a view leaves the session running.

To put an existing log stream beside a build, open the build and drag the log session from either sidebar view to the right edge of the build pane. Release when **Split right** appears. You can also click **Split left and right** on the tab bar, then click the log session to fill the empty pane. This works even if the logs are already open in another tab.

| On desktop | Result |
| --- | --- |
| Drag a session to an edge | Move the terminal into a new split on that side |
| Drag a session to the center | Fill an empty pane or replace its view. Two panes already in the tab swap places |
| Drag a pane title to another pane | Swap at the center or split at an edge |
| Drag a session or pane title onto a tab | Fill an empty pane or split beside that tab's focused pane |
| Drag a pane title to **+** or empty space on the tab bar | Give the pane its own tab |
| Drag a different tab onto a pane | Merge the tab with its existing splits intact |
| Drag a tab along the tab bar | Reorder tabs |

You can also choose **Move into current tab…** in a session menu, **Move pane…** or **Move to new tab** in a pane menu, or **Merge into current tab…** from a different tab's context menu. Pick a destination pane and direction. Esc cancels the operation. When a move crosses workspaces, confirm the transfer of the whole Rex session. An empty source tab closes automatically.

The controls at the right end of the tab bar split or maximize the focused pane. Drag a divider to resize or double-click it for equal sizes. A number on the tab shows its pane count and a colored dot summarizes activity. See [a terminal, agent, diff and tree in one tab](assets/ade-host.png).

Click the terminal or the empty part of its title bar to type there. Dragging a divider keeps keyboard focus. Only the focused writable Ghostty terminal shows a cursor. An application can still hide it or choose a steady cursor. Opening search, drafting a message or leaving the browser hides the terminal cursor until focus returns.

Each terminal pane has a **…** menu for terminal details, fitting, reconnecting, file transfers and layout actions. The copy button appears when you select text.

- **Open a new shell** with **+** on the tab bar. Run **New terminal here**, **Split right here** or **Split below here** to use the foreground program's directory. A folder's context menu offers **Open terminal here**. If the host reports a different starting directory, check it before enabling input.
- **Switch** by clicking a tab or pressing Alt+PageUp or Alt+PageDown. If the tabs overflow, use the mouse wheel over the tab bar to browse them. A connected terminal follows the page switch immediately. Wait for synchronization before typing in a newly attached terminal.
- **Retrace your steps** with the two arrows beside the sidebar toggle. For example, leave a Git comparison to edit an agent reply, then check a terminal on another host. Go back twice to return to the comparison. Go forward to finish the reply. The commands **Go back to pane** and **Go forward to pane** show the destination and work even when the bar is too narrow for the arrows. Alt+Backquote still switches between the two most recent panes.
- **History** follows open panes across tabs and workspaces in this browser page. Closing or hiding a view removes it from history. A new visit after going back starts a new path. The arrows leave the browser's own navigation and terminal key bindings alone.
- **Name a tab** by double-clicking its title. Right-click to restore its automatic title. A split tab uses its first pane for the automatic title, so moving focus leaves the name stable.
- **Preview a tab** by hovering over its title. The numbered layout shows which pane was focused. Each row identifies a host, program or view, and the last known directory or file when available. Click a row or its number to jump straight to that pane. Browsing the card leaves the foreground terminal in control of the keyboard.
- **Use the keyboard** by pressing Ctrl+Shift+P in a desktop terminal and choosing **Focus tab bar**. Hold Ctrl (Command on macOS) with Left or Right to preview other tabs without switching. Press Down to enter the pane list. Use Up and Down, then Enter, or press a number from 1 to 4. Esc returns to the tab.
- **Manage tabs** with Left and Right to switch, Home and End to jump to the first or last, Shift+Left and Shift+Right to reorder, F2 to rename and Delete to close. Enter focuses the selected pane.
- **Merge with the keyboard** by focusing the destination tab, then holding Ctrl (Command on macOS) and pressing Left or Right to focus another tab while keeping the destination open. Press Shift+F10 and choose **Merge into current tab…**. Esc returns focus to the tab.
- **Close a tab** with **×** or Delete in the tab bar. A single independent terminal asks before ending the process. Closing a split tab releases its views and keeps the programs running. Ending an agent is a separate action.

Rex Web remembers tabs, names and split ratios. Older single-workspace layouts open in **Unassigned**. Clearing site data resets local preferences and signs you out. The shared layout returns after sign-in. The browser loads other tabs on demand. It keeps up to three hidden panes on desktop, or four when leaving a four-pane tab. Narrow screens keep one. They stream read-only for up to 90 seconds. To save bandwidth, a hidden ADE viewer may disconnect sooner after 128 KiB of full-screen redraws or 512 KiB of ordinary output. The program keeps running. Returning requests the latest screen and up to 1,000 recent rows, so older local history may disappear. Scrolling up, selecting text or leaving terminal search open exempts that pane from the traffic limit. The time and pane limits still apply. Visible splits retain their input settings.

If you return soon after a traffic or capacity eviction, **Syncing** may show the last known screen while the terminal reconnects. This preview is a still image of the text grid kept in this page for up to 90 seconds. It can omit image overlays. Wait for input access before typing. Keys pressed while reconnecting are never replayed.

## Check progress and reply on a phone

1. Tap **Overview** in the session list or the activity icon at the top of a terminal. An amber dot means a task needs attention. Tap a task to inspect its output. Opening a new view from Overview starts read-only.
2. Tap the terminal name at the top left to return to the session list. Tap a session to switch to it. Terminals follow the page switch unless opened read-only. Viewing progress leaves the software keyboard closed.
3. To reply, tap **Enable input** if locked, then **Write a message**. Check the host and terminal above the draft. **Insert only** pastes the text. **Send with Enter** also submits it and can run a shell command. Close the box to keep a draft, then tap **Continue editing draft** when you return.

<p>
  <img src="assets/phone-overview.png" width="220" alt="Activity overview with a waiting task and a running task at 67%">
  <img src="assets/phone-terminal.png" width="220" alt="A single terminal with a progress indicator and Write a message at the bottom">
  <img src="assets/phone-reply.png" width="220" alt="Draft addressed to a specific host and terminal with Insert only and Send with Enter actions">
</p>

When the desktop terminal is taller than the screen, the phone follows the live line. Swipe to read older output and tap the down arrow to return. You can pan across wide lines. Opening a terminal on a phone leaves its size unchanged. Use **… → Fit to window** to request a resize.

The keyboard icon reveals terminal keys, arrows, Esc, Ctrl combinations, **Insert** and **Paste**.

Phones show one pane at a time. Arrange workspaces, tabs and splits on desktop. Choose **Workspaces** in the session list to browse groups created on another device. Opening a different pane in an existing split leaves the desktop selection alone.

## Terminal input and display

### Compose terminal input

With input enabled, click the pencil beside the input switch on desktop or tap **Write a message** on a phone. Type, paste or dictate in the native text box. Enter adds a line. **Insert only** pastes the draft into the terminal. **Send with Enter** (Ctrl+Enter or Cmd+Enter) also presses Enter. In a shell, this can run commands. Esc closes the dialog and keeps the draft. A dot on the pencil means there is a draft to resume.

Type `@` after a space or at the start of a line to find files from the terminal's host. For example, type `@src/` to browse a subdirectory. Use Up and Down to highlight a path. Tab continues into a directory without spaces. Enter or a tap replaces the lookup with a shell-quoted path. Shift+Enter adds a line while suggestions are visible. Esc dismisses suggestions first. If the directory changes during selection, pick the file again. A file reference from the inspector includes the `@` prefix and any selected line range.

Drafts stay in this browser tab's memory. They follow their original host, session and pane across switches, reconnections, sign-in after expiry and undo. The browser tab keeps up to 16 drafts for disconnected panes, including the text selection and pending attachments. Sending clears that draft. Reloading the page or signing out clears them all.

When you switch desktop tabs in the middle of an edit, returning to the same pane reopens the input box at your selection once input is available. Clicking the terminal itself before switching makes the next visit focus the program. A disconnection or input lock clears this focus preference. After reconnecting, enable input and choose **Continue editing draft**.

In the terminal itself, Shift+Enter and Ctrl+Enter insert a bracketed line break when supported. Otherwise they send an extended Shift+Enter sequence that the foreground program must recognize.

### Insert files and paths

- **Remote paths** — Choose the folder icon inside the text box or **Insert remote path** from the pane menu. Check multiple files and folders. If Rex returns a partial listing, type a filename prefix to search the full directory. Click a folder name to enter it, or use **This folder**. Choose **Relative** or **Absolute**, then **Insert**. Ctrl/Cmd+Enter also inserts the selection. If the shell changed directory, select again or use absolute paths.
- **From Files** — Drag a remote entry to a writable terminal on the same machine to paste its absolute path. Drop it on the pencil or hold Shift to put it in a draft. The context menu offers both actions. Paths are quoted for a POSIX shell. Inserting a path does not press Enter.
- **Local files** — Use the paperclip, paste files into the text box or drag them from your desktop to the pane. Remove unwanted items before confirming. **Insert only** and **Send with Enter** upload to randomly named files in the target host's `/tmp` (`/var/tmp` on HTTPS hosts to accommodate Rex's free space requirement), then append the paths in selection order. You can cancel while uploading. If a transfer fails, no paths are inserted. Files already uploaded remain on the host and can be reused by the draft. Check **Files** for transfer results and delete temporary files when finished.

If the pane disconnects during upload, check the destination and review the draft before trying again. A tab that lost focus during upload asks you to confirm when you return.

### Preferences

Choose English or Simplified Chinese at sign-in or in **Settings → Language**. Each browser remembers its choice. Switching languages preserves drafts and connections. Names, paths, program messages and terminal output stay in their original language.

**Ghostty** is the default terminal engine. Open **… → Terminal details** to check which engine a pane uses. Independent hosts always use Ghostty. To change the engine for Rex terminals, go to **Settings → Preferences → Terminal engine**. The choice applies to new connections. To switch an open pane, choose **… → Reconnect**, review the restored screen and select **Enable input** when ready. The program keeps running on the host.

Ghostty draws on Canvas and sizes rows from the font. The temporary xterm.js fallback has separate renderer, line height and cursor motion controls. If Ghostty fails during initialization, Rex Web reports a fallback when available.

In **Settings → Preferences**, choose navigation on any edge, comfortable or compact spacing, font, size and colors. Top and bottom session bars scroll horizontally. The font preview includes keyboard symbols and Nerd Fonts icons. Every font choice uses the same bundled symbols, so no client installation is needed. The choice controls the text face. JetBrains Mono ships locally for Latin text. Other scripts and color emoji use system fonts. The icon set loads in the background when you open a terminal or the preview.

On a slow link, use **Ctrl+Shift+M** (Mac **⌘⇧M**) to draft locally. Press **Ctrl+Enter** or **⌘+Enter** to submit. With the latency indicator enabled, two samples of at least 120 ms highlight the pencil button. Wide panes also show **Edit locally**. A brief underline on the input control means the browser has sent input. Check the program output for confirmation.

The latency indicator samples visible panes about every 12 seconds, including read-only panes. It measures a round trip through the gateway to the ADE host or the official Rex control connection, including scheduling. Program echo and drawing take additional time. A dash means no sample or a timeout. Hidden panes pause sampling. If the connection falls silent after typing, the pane checks more frequently and can start a read-only reconnect in about 13 seconds. Check the last input before trying it again.

### Scrollback and full-screen apps

Use **Settings → Preferences → Scrollback lines** to request 5,000 (default), 10,000 or 50,000 lines per pane in the browser. The exact number retained by Ghostty depends on how lines fit into memory pages. Larger buffers use more memory, especially with wide terminals and multiple splits. Lowering the limit can immediately discard older lines. Raising it cannot retrieve history the server no longer supplies.

- **Read earlier output** with the wheel or a vertical swipe. Incoming lines keep your place until older lines fall out of the buffer. Use the down arrow in the pane toolbar to jump to live output. Touch scrolling respects reduced motion and leaves mouse-aware applications in control when input is enabled.
- **Insert a line break** in a terminal chat with Shift+Enter or Ctrl+Enter. Rex Web pastes a newline when the program enables bracketed paste. Otherwise it sends the extended Shift+Enter sequence, which requires support from the program. Enter alone keeps its usual behavior.
- **Find text** in the active buffer with Ctrl+Shift+F (Command+Shift+F on macOS), the search icon or the pane menu. Ghostty shows the position and number of matches from top to bottom. Use Enter or F3 for the next match, Shift+Enter or Shift+F3 for the previous one, and Esc to close. On mobile, use the read-only strip or the touch key bar. Ctrl+F still goes to the terminal.
- **Jump between prompts** with ↑ or ↓ in an empty search field or choose **Previous prompt** or **Next prompt** from the command palette. Ghostty offers these controls in normal scrollback after receiving an OSC 133 prompt marker. They work read-only. The host does not inject shell hooks, and a reconnect can lose earlier markers.
- **Full-screen programs** such as Vim can use a separate, alternate screen. The application controls its own history. Browser search sees only the active buffer. Enable input to navigate inside the application. When reconnecting inside a full-screen app, Rex Web also restores the underlying shell history when available in the snapshot. For an inline Codex session, start `codex --no-alt-screen`.

### Overview and sizing

**Overview** groups panes by host and puts blocked work first. Select a status to filter, then choose a pane or use **Next waiting pane**. **Awaiting reply** and Alt+N cycle through blocked panes, including snoozed ones. They skip reports, errors and failed checks. Session order in the sidebar stays as you arranged it.

![Activity by host with blocked work first and progress for running tasks](assets/activity.png)

Programs on both independent and official Rex hosts can send [Rex program reports](https://www.superlogical.com/rex/docs/build/program-status) (OSC 7501). A single terminal can report work in progress, a child waiting for a decision and a failed check. The inbox counts that terminal once. Expand its task or open Overview to see the named entries. A new request or error wakes a snoozed terminal. Progress and the removal of individual entries leave the other known issues snoozed.

Answer a terminal's authorization, question or sign-in prompt in the original program. Its status text cannot grant permission. Only an ACP conversation can display an actionable agent permission request. Missing reports appear as unknown. A terminal bell briefly highlights its row.

The bell in Overview enables background notifications for this browser. Allow notifications when prompted. While the browser tab is hidden, newly blocked, completed and failed tasks can trigger generic alerts. Terminal notification events also produce a generic alert. No terminal text, host label, path or task title appears in the notification. Click the alert to locate the pane. Browser and operating system settings affect delivery.

Visible pages and hidden pages with notifications enabled share one status control connection per host. Updates are batched for about 180 ms. After 45 seconds without relevant events, the service checks a snapshot. Host configuration is checked about every 20 seconds. If the subscription fails, the browser uses HTTP while retrying. The last subscriber leaving closes the connection. These subscriptions cannot send terminal input.

Read-only panes retain the program's size and allow scrolling. Desktop input enables automatic fitting by default. On mobile or with auto-fit off, choose **… → Fit to window** on the pane. If another client owns sizing, Rex Web keeps the existing dimensions and leaves the queue. Disabling input releases sizing control. Other clients can still type independently.

### Terminal details and history

On desktop, **Details** follows the focused terminal and shows its host. Moving to a conversation or file clears the previous terminal's actions. Return to the terminal to copy its screen or adjust its size.

Choose **Terminal details** in the pane menu or command palette. The size row shows who controls the terminal. Use **Take control** to resize it to this pane or **Release control** to let another client manage it. On Rex, the size owner can share the light or dark scheme with programs. Disable **Sync theme when controlling size** under Preferences to keep changes local.

On Rex hosts, **Listening ports** lists TCP addresses reported by Rex for processes in this terminal. A count appears on wider pane toolbars. Copy an address or refresh the list from the dialog. A loopback address belongs to the machine running the terminal. The web client never forwards traffic to the listener or probes it. An HTTP shortcut is offered only for a matching non-loopback IP on the local Web host. A service may still require TLS or another protocol.

**Copy screen** uses the visible browser viewport. Clipboard access requires browser permission.

For a live independent terminal, **Copy history** and TXT use the active screen and up to 2,000 scrollback rows loaded in this pane (4 MiB limit). A new connection requests 1,000 recent rows. A full-screen program may offer only its current screen. The result tells you which portion was available. If output changes during a long copy, wait for a pause and try again. After exit you can still retrieve the output retained by the host.

When copying a long command after reconnecting, check the line breaks before running it. The current independent core can turn a soft wrap into a newline on restore.

On Rex, **Copy history**, TXT, HTML and VT use the screen and scrollback retained by the Rex server, up to 32 MiB. VT contains terminal escape sequences. Inspect a file before replaying it.

When the current program has a recovery record, **Resume available** indicates what Rex reported. Rex Web leaves the choice to resume a program to the user.

## Keyboard, mouse and clipboard

For a reliable copy, drag to select and check that **Copy** is enabled in the pane’s **…** menu. Use it or press Ctrl+Insert. In a mouse-driven app, hold Shift while dragging in Ghostty, including on macOS. The pane’s **Terminal details → How to copy and paste** provides a quick reminder.

| Task | What to do |
| --- | --- |
| Select terminal text | Drag over text. Rex Web only copies when you ask. If the app handles mouse input, use Shift + drag. The temporary xterm.js fallback on macOS uses Option + drag. A highlight inside Vim, tmux or another TUI belongs to that app. |
| Copy a Web selection | Use the copy button, **… → Copy**, Ctrl+Insert or ⌘C. Ctrl+Shift+C also works if the browser passes it through. These copy shortcuts never send an interrupt. |
| Use Ctrl+V | In the terminal, Ctrl+V goes to the foreground program. In Vim normal mode it starts Visual Block selection. |
| Use Ctrl+C | With a Web selection it copies. Without one it sends the interrupt key to the program. This includes a TUI with only its own selection highlighted. |
| Right-click | With a Web selection or ordinary shell, open the Rex Web menu. Without a Web selection, a writable program tracking the mouse receives the click. Alt + right-click or **…** opens the Web menu in either case. Shift + right-click leaves the menu to the browser. |
| Paste into a writable terminal | Press Ctrl+Shift+V or ⌘V, or choose **Paste**. Other platform shortcuts work if the browser emits a paste event. Multiline text asks for confirmation unless the app has enabled bracketed paste. A trailing newline can execute a command. |
| Copy output without selecting | Choose **Copy screen** for visible text or **Terminal details → Copy history** for available scrollback. Read-only panes allow copying. |
| Paste on a phone | Use **Write a message**, long-press in the text box and choose the system paste action. Review before inserting or sending. The terminal key bar’s **Paste** button goes directly to the terminal. Its Ctrl+C and Ctrl+V buttons send control characters to the program. |
| Copy or paste in a draft or editor | Use the usual text field shortcuts. A draft holds pasted files until you confirm. Vim and tmux use their own registers or buffers for internal copy and paste. |

Browser permissions can block menu clipboard access. Use the system paste shortcut if reading the clipboard is denied. Text from the active, focused, writable terminal can also reach the clipboard through OSC 52, for example from a configured editor, a shell tool or Pi. Rex Web ignores OSC 52 read requests. Inspect clipboard contents before pasting into a shell.

## Paste screenshots

With input enabled on a local or HTTPS host, paste a PNG directly into the terminal with Shift+Insert, ⌘V or **Paste**. Keep the destination pane focused and the same foreground process active. For an ordinary shell or another program, paste the file into **Write a message** to review it and insert a file path instead.

- **Codex** — Wait for its input field. Rex Web checks the process and bracketed paste mode, saves the PNG, rechecks the PID and performs one bracketed paste. Look for `[Image #1]`. Backspace removes it. Press Enter yourself to submit.
- **Pi** — Confirm path insertion and ask Pi to use its read tool on the file.
- **agy** — Confirm insertion and check for the media attachment indicator.

Pasting an image never starts or restarts these tools. Rex Web does not store model credentials. Attachments are limited to 12 MiB and 32 million pixels. Independent hosts store pastes under `attachments/` in their private state directory. Local Rex pastes use `/run/user/<uid>/rex-web-attachments`. A later paste removes files older than 24 hours in the respective directory. On Rex HTTPS hosts the native transfer creates `/var/tmp/rex-clip-<random>.png` with owner-only permissions. Rex Web cannot remove remote files, including files uploaded before a paste was canceled. Remove them on that host when finished. Copies managed by other programs have their own lifecycle.

### Inline images

Pi can send [Kitty graphics commands](https://sw.kovidgoyal.net/kitty/graphics-protocol/) for direct, chunked PNGs, replay by ID and deletion. Reconnection restores static images positioned by row and column when present in the [pinned Ghostty snapshot format](https://github.com/ghostty-org/ghostty/blob/18a63623ef8699cfe2c98e1c001935613c9d362d/src/terminal/snapshot/snapshot.ksy). The browser never opens paths from terminal output to recover an image.

Each pane caches up to 24 images and 32 million pixels total. An additional index holds up to 8 MiB of Base64 text per pane to reuse identical PNGs when an application retransmits them during scrolling. This saves decoding work in the browser. The full data still travels over the connection. Live PNGs are limited to 12 MiB each. Animation, relative or virtual placement, complex cropping, multiple placements per image and complete image scrollback are unsupported.

## File transfers

In a desktop pane’s **…** menu, choose **Upload to working directory** to select local files. **Download from working directory** asks for a single filename in that directory. The host supplies the directory from the foreground process or its child shell. If neither is available, the shortcut stops. Use **Files** on a phone or to specify a path.

**Files → Transfers** collects tasks across hosts and panes in this browser tab. The badge counts pending tasks and flags failures. Check the current stage and average speed, cancel a task with **×**, or clear finished entries. The list retains up to 40 records. Three tasks can run at once. Others wait in the queue.

Targets stay fixed when you change sessions, close panes or hide Files. Refreshing, closing the browser tab or signing out interrupts transfers and clears the list. The final commit cannot be canceled. Terminal input locks do not restrict file operations. Local downloads over 64 MiB (16 MiB on narrow screens) go directly to the browser download manager. The same applies if buffering another file would exceed 128 MiB (32 MiB on narrow screens) across active downloads and recent Blob URLs in this tab. Monitor or cancel these downloads in the browser. These thresholds govern file payloads, not total browser memory.

### Rex HTTPS transfers

With an available terminal, **Files** opens the Rex directory tree. Expand the target folder, verify the path in the address bar and choose **Upload file** or **New folder**. Right-click a folder to target it directly. Choose a file to preview or download it. New files use mode `0600` and new directories use `0700`.

**Transfer by path** also works with no terminal session. Enter an existing upload directory or an absolute or home-relative download path such as `~/src/README.md`. After a manual upload the download field points to the uploaded file.

Native transfers support regular files up to 64 MiB each. Wildcards and directory archives are unavailable. Rex Web stages data in `/var/tmp` and downloads also use browser memory. Rex may require at least 2 GiB of free space at the destination.

Transfers use a temporary `rex-web-transfer-*` session with a Rex FS block and `rex.data.bytes.v1`. They send no terminal input. If a control connection fails, check for a leftover session before removing it. Progress separates browser and Rex stages. The download estimate uses archive bytes and verification finishes before browser delivery.

Rex Web serializes the preflight check and upload for the same HTTPS origin and literal path within one server process. Existing filenames fail the check. Other paths to the same file (including home-directory aliases), other server instances and external writers are outside this lock. Another process can create a file after that check and Rex may overwrite it. Canceling cannot guarantee rollback of bytes already delivered. Remote Rex determines path resolution, permissions and symlink behavior.

## Find a file by name

On desktop, focus the terminal, conversation or working file pane and press **Ctrl+Shift+K** (**Command+Shift+K** on macOS). Choose **Files** or type `#`. Check the host and repository above the results. The search uses the active pane's working directory even if the inspector was last browsing a different machine.

Type `#auth/token:42` to find a path such as `src/auth/handlers/token.py` and jump to line 42. Spaces can also separate fragments. A literal filename ending in `:42` takes precedence. Use ↑ and ↓ to choose a result.

- **Enter** opens the file in the inspector, reusing any unsaved copy there. Press **Esc** to leave a floating inspector.
- **Shift+Enter** opens a read-only file pane. An existing pane for this path and host is reused. You can also keep a clean file from the inspector with **Open in pane**. This carries the visible source line across. Markdown line jumps use the source view.

Search covers tracked paths and new files Git does not ignore. The switcher displays up to 50 matches. Narrow your query for more. When the list is incomplete or a host lacks search support, use **Files** to browse. A listed file may have moved or been deleted. Search is available on independent hosts and local Rex. For a fixed commit comparison use its file list to stay on the recorded revision.

## Browse and edit files

**Files** starts in the pane's working directory or falls back to the account's home. Enter an absolute or relative path, filename or `~` and press Enter. You can switch hosts independently of the terminal.

On independent ADE hosts, the same file operations are available over private local and remote connections. Confirm the displayed host and full path before a save, rename, transfer or deletion. A disconnect during a write can leave its outcome uncertain. Refresh before retrying.

On Rex HTTPS hosts, a terminal provides directory listings, path insertion and read-only previews. If a listing is truncated, type a name prefix to narrow it. You can create folders and upload new files. To edit, rename or delete remote files, use an application on that host. Rex enforces permissions and resolves symbolic links.

- **Layout** — On desktop, **Files**, **Changes** and **Details** share one resizable panel. Switching tabs keeps the panel width, expanded view and current folder. Opening a file makes room for the editor alongside the tree. Drag either divider to resize and double-click to reset. On a phone, the tree and file contents appear separately.
- **Navigation** — Folders load on demand in pages of 80. Search filters the current directory. Open up to ten tabs. Older non-editing tabs are reused first. Each tab keeps its host and path when you switch the tree to another host.
- **Editing on independent hosts and local Rex** — Click the pencil for CodeMirror syntax highlighting, line numbers, undo, indentation, wrapping and search. Use Ctrl/Cmd+F to find and Ctrl/Cmd+S to save. A dot marks unsaved edits. Drafts survive tab switches within Files and layout changes. Refreshing or closing the page discards them.
- **Preview** — Markdown opens rendered. Switch to source or preview the draft. Relative links stay on the file's host. External HTTP(S) links open on click. Raw HTML and automatic image requests are disabled. Downloads use the saved version.
- **Images** — PNG, JPEG, GIF and WebP files up to 12 MiB are identified by signature. Click to toggle original size and fit. Download larger images. SVG is never executed as a web image.

### Local file operations and limits

These operations apply on the local Rex host and on each independent ADE host.

Right-click a folder to create a subfolder. Right-click a file to open it, copy its absolute path or download it. The blank tree area targets the current directory. Rename uses `renameat2` with `RENAME_NOREPLACE`. Clean tabs follow the new path. Pending edits or saves block conflicting operations.

**Permanent deletion cannot be undone.** Verify the host and full path before confirming. Directory removal deletes contents recursively without following symlinks or crossing mount points. Errors or interruptions can leave a partially deleted tree. Refresh to check. Identity checks cannot rule out simultaneous external renames.

For uploads, verify the destination first. Progress advances after each 256 KiB chunk is acknowledged. The target filesystem must support `O_TMPFILE`. The anonymous temporary file gets its name only at commit, without replacing an existing entry. If you disconnect during commit, refresh to check the result.

Editing requires a writable UTF-8 regular file owned by the account, with one hard link and a maximum size of 128 KiB. Uniform CRLF endings are preserved. Mixed endings become LF. A version conflict keeps the draft and shows the on-disk content for manual merging.

Saving prepares a complete file in the same directory, preserves ordinary permission bits, rechecks the version and replaces the file atomically. An external writer can still race the final check. ACLs and extended attributes are not copied.

These operations require Linux `openat2` and `/proc/self/fd`. The path bar resolves real paths. Writes do not follow symbolic links. Special files, `/proc`, `/sys`, `/dev` and filenames containing backslashes are excluded.
