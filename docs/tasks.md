# Tasks, interruptions and checks

[Documentation](README.md) · [Daily work](guide.md) · [Inbox](#handle-an-interruption) · [Run checks](#verify-a-task-on-one-or-more-hosts) · [Review changes](#review-a-task)

Use a task to keep a goal, related panes and check results together. For example, link a build terminal and a test terminal on another host. You can also follow [activity across hosts](terminal.md#track-activity-across-hosts) without creating a task.

## Manage development tasks

Choose **Tasks → New task** in the sidebar, or **Link to a new task** in a terminal’s **…** menu. Enter a goal. You can leave a task unassigned, link existing panes or start a new process. A task can have one primary terminal or [managed conversation](agents.md) and additional linked panes on several hosts.

The gateway shares tasks and goals across its logins. Keep secrets out of them. If another edit wins a conflict, copy your unsaved text before closing the dialog, check the latest task and reapply your edit. Use ↑ and ↓ to move between tasks and Esc to go back.

### Start work in a new process

1. Check the host, program and absolute working directory. Only a shell can use a blank directory. Install and authenticate any CLI on the host first. The process runs interactively with the account’s permissions and the program’s existing approval settings.
2. To isolate the work, enable **Create a Git worktree on the selected host** and enter a new branch. **Check repository** shows the starting commit and sibling directory. Local edits stay in the original checkout. Use a trusted repository and install any required dependencies in the new worktree.
3. Choose **Create and start**. Closing the dialog leaves a submitted launch in progress. Check the new pane for startup errors. To start another process without replacing the primary pane, choose **Add pane**.

**Other program…** accepts an executable and space-separated arguments. Use single or double quotes for spaces. Variables, redirects and pipes are literal. Start a shell for shell syntax. Arguments can appear in the host process list even though the task record omits them.

For an **ACP** profile, check the host, profile and absolute directory. The program can access the account’s files and contact paid services. The goal opens in an unsent draft on this page.

If an ACP start is unconfirmed, open the task and choose **Find and link conversation**. This checks the original host's receipt and restores the link and checkout baseline. It leaves drafts alone and sends no message. If another task holds the conversation, check that task first. The host can lose receipts after a restart or enough other actions. If the receipt is unavailable, check the directory and session list, then use **Edit** to link the correct pane manually. Starting again can create a second process.

### Reply and finish

- **Open terminal** follows the [page input switch](guide.md#control-where-typing-goes). **Reply** opens a draft. **Unlock and reply** enables input for the whole page first.
- **Goal** appends the goal to the primary pane’s draft. Inspect the text before sending, especially in a shell. Use the running program’s interrupt or exit command to stop it.
- Choose **For review** to flag work or wait for a completion signal from the primary terminal. Only you mark a task **Completed**.
- **Archive** hides the task and releases its terminal associations. It keeps sessions, branches and files. Restore it under **Archived**.

To remove a worktree later, first check its path with `git worktree list`, review its changes and stop its programs. Use `git worktree remove <path>` from another checkout.

## Handle an interruption

Open **Inbox** for questions, permissions and errors from linked or unlinked panes, failed or uncertain checks and tasks ready for review.

The inbox, **Needs attention** sidebar and page title count the same unsnoozed items. Each task counts once, even when several panes and checks need attention. Each unlinked pane counts separately.

Choose a sidebar row to open a waiting pane or inspect a failed check. When several items need attention in one task, the row opens its inbox details. Pending panes and checks appear before the goal, with questions and permission requests above errors. The primary pane and split layout stay the same.

Use Up and Down to select a row. Press Enter to focus the first action, then Enter again to follow it. **Open conversation** leaves approval to you. **Preview** reads a terminal snapshot without enabling input. **View check result** jumps to the failed or uncertain run.

After you choose **Collect report only** in an [agent conversation](agents.md#delegate-a-review), the lead appears in the inbox when a report arrives. **Review report** opens the first pending report, even after the lead has ended. Opening it leaves the reminder in place. **Mark reviewed** clears that report on every device. Permission requests and errors take priority over reports.

**Snooze 15 min** hides a row in this browser tab for 15 minutes or until the interruption changes. If an agent exits unexpectedly, **Mark as read in this tab** clears its alert here, including after reload. The error remains in Overview and the conversation. Ending an agent yourself leaves the task stage unchanged.

## Work across terminals

A planned task can start a program later. Open the task and choose **Start a terminal or agent**. Use **Add terminal** or **Add pane** to launch another program. Use **Edit → Link more panes** to attach an existing terminal or ACP conversation. Each additional start keeps the earlier terminals and any worktree review bases. When changing the primary terminal, uncheck the previous one to detach it.

- Above the terminal, open **Linked terminals and task actions**. The number counts linked terminals and conversations. Choose a host and session to switch to that block in its own workspace. On a phone this also works across desktop splits. All linked terminals follow the page input setting. Managed conversations have their own composer.
- On desktop, **Open together** puts two to four linked panes from one workspace in a shared tab. Confirm the move if any are already open. Other panes, processes and drafts stay in place. Switching between different workspaces does not move sessions. To arrange those terminals together, first [move their sessions to one workspace](guide.md#organize-sessions-in-workspaces).
- After running checks, use **Add check results to draft** from the same menu in a writable terminal or an editable ACP conversation. It inserts the latest names, destinations and statuses. Review the text before sending. The commands and logs stay out of this summary.

## Keep references with a task

In the pane menu or command palette, choose **Add reference to task…** from a terminal, a selected file in the tree, a preview or an open Git diff. Check the host, path or terminal and the preview. Pick a task and choose **Add reference**. A terminal already linked to a task preselects it. A resource always asks which task to use.

Open **References** in task details and pick an entry to read the original location again. The preview reports whether it still matches. A working diff uses its original base even if HEAD has advanced. A comparison of two commits keeps both endpoints and ignores subsequent edits. A terminal compares at most the last 60 lines of captured output, up to 128 KiB. A running terminal supplies only a screen excerpt, which can be shorter or change after a resize. A truncated file or diff compares only the portion shown. If the source disappears, the reference stays available for removal. Removing it leaves the original intact.

Each task can hold 24 references. Signed-in users share the source addresses, comparison bases and fingerprints. The task stores no copy and sends nothing to an agent. Use HTTPS or localhost. If a Git host cannot report the comparison base, update the host first.

## Verify a task on one or more hosts

1. Link a terminal or conversation on each host to the task. Choose **Run check** in the task or in **Linked terminals and task actions** above a linked pane. **Checks** also opens the form when there is no outstanding failure. Enter a short name and the command you want to run. For example, use `mise run test` if the project defines that task and mise is on the server's PATH.
2. Select the destinations and inspect each absolute directory. The initial path comes from the linked terminal's current process. You can change it without moving that terminal. Each checked row runs once with the target account's permissions, in a separate non-login `/bin/sh`. This can modify files in the selected checkout. No files or environment variables are copied between hosts.
3. Choose **Run check**. Portico creates a separate terminal per destination and records the exit code on completion. Zero means the command passed. A program that prints success and exits nonzero still fails. An invalid working directory prevents the command from running. Closing the dialog or browser leaves the checks running. Reopen the task to pick up results after a disconnect.
4. **View output** shows up to 60 recent lines. You can refresh or download the available output. A running terminal offers a screen excerpt. After exit you can also retrieve the retained history. **Open terminal** follows a running check. **Stop check** terminates its terminal and discards that output. After completion, **Close output** removes the retained terminal while preserving the result. These actions ask for confirmation and leave sibling blocks alone.
5. The latest run for each name, host and directory appears first. Expand **History** for earlier runs. Failed and uncertain checks enter the inbox. Choose **Mark as read** to acknowledge one, or fix the issue and open **Run again…** for that destination. For an unconfirmed launch, inspect the named session before retrying. A new request can execute the command again.

### Inspect a failure

On desktop, a red **Checks** button opens the recorded failure or uncertain result over your current split. You can also choose a single failed check under **Needs attention**. Read the source host, path and time above the output. Use **Add summary to draft** to append the check name, origin and status to the named terminal or agent. It preserves existing text and leaves out the command and log. The target must already be editable and linked to this task. Esc returns to the pane without resizing the terminal or requesting input.

[Checks on a reviewed commit](agents.md#verify-a-reviewed-commit) also group runs by requesting conversation and commit range. Use **Find terminal** on an unconfirmed launch to look up its receipt. **Open requester** takes you back to the conversation where you can select reports and check the same revision again.

Keep secrets out of commands and output. Commands may be visible to other processes. By default Portico stores the name, directory, destination, times and result. To reuse a command across devices, explicitly save it on submission. **Rerun…** opens an editable form. **Forget command** removes that run's saved command from the shared record. The host retains its own output until you close the check terminal. Results describe past runs, with no guarantee that files have remained unchanged.

## Review a task

Select **Review changes** on a task's terminal or ACP conversation. **Current pane** shows uncommitted work against HEAD. **Current workspace** lists repositories with local changes. For a worktree created from a task, **Task base** includes changes already committed by the agent since the starting commit. Select a path to read its combined diff. A rename appears as deletion and addition.

Choose **Open in a separate pane** while viewing **Task base** to keep that comparison beside the terminal. The pane shows **Since** and the starting commit. You can keep a second Git pane for uncommitted work in the same directory. Refresh either pane to read the current checkout. A collaborator's **View changes** also uses the recorded base when its directory matches a linked task worktree. It cannot establish who made a change.

From a task comparison or a fixed two-commit comparison, choose **Open working tree changes in pane** in the pane menu or command palette. This opens or focuses a separate view of uncommitted changes in that checkout. **Previous pane** returns to the original comparison and its selected file.

To annotate changed lines, compare a file with its last reviewed version or collect comments for a terminal, see [Review a diff and collect comments](files.md#review-a-diff-and-collect-comments).
