# Daily work in Portico

[Documentation](README.md) · [Terminal](terminal.md) · [Files and Git](files.md) · [Tasks](tasks.md) · [Phone](#check-progress-and-reply-on-a-phone)

After signing in, select a running session in the sidebar or choose **New terminal**. The shell runs on the execution host. You can leave the browser, come back later and pick up the same session.

## Open a terminal

1. In an empty workspace, press **Enter** on **New terminal**. To pick a particular machine, choose **+** beside its name. The global **+** and **New terminal** use the last focused host or the first available host.
2. Check the host and folder in the pane header. Run `pwd` to confirm the working directory. In a split, click the intended pane before typing.
3. To keep a second shell beside the first, choose **Split left and right**. Check the proposed directory and press **Enter**. If it changed, Portico shows the new path and asks you to choose again. You can also use the host’s default directory, open a file tree or Git changes, or pick a configured agent. The empty split starts nothing by itself.

The sidebar lists sessions on each host. A **pane** shows one terminal or another view. Each **tab** holds up to four panes. A **workspace** groups related tabs and sessions across hosts. You can use **Unassigned** indefinitely.

| What you want | What to do |
| --- | --- |
| Leave a build running | Choose **−** or **Hide and keep running**. Reopen the terminal from its host or workspace. |
| End the shell | Choose **×** on the terminal and confirm **End terminal**. This ends the process and cannot be undone. |
| Close a whole tab | Closing a split tab keeps programs running. Closing a single terminal tab asks before ending its process. |
| See the working diff or read a file | Use [Files or Git](files.md) in the tab bar. The pane’s **…** menu also offers persistent file and Git views. |
| See what needs a response | Open **Overview** for live status or [Inbox](tasks.md#handle-an-interruption) for pending items. |
| Return from another page | Select **Portico**. Find **Settings** beside it, or in the tab bar when the sidebar is hidden. |

### Control where typing goes

**Input on** and **Input locked** control terminal typing across all hosts, workspaces, tabs and splits on this page. Desktop pages start with input on. Phones start locked. Use the switch in the desktop tab bar. On phones it moves from the session list to the bottom of the active terminal. Refreshing retains the page setting. Other pages and devices can change their own settings independently. The switch leaves file editing and agent conversations alone.

Select a terminal from the sidebar, tab strip or quick switcher. Only the focused terminal receives your keys. New, reopened and reconnected terminals all follow the same page switch. To watch without typing, select **Input on** to lock the page. Locking keeps drafts and cancels pending sends. Keys pressed while locked are discarded.

Two clients can type into the same terminal. Their keystrokes can interleave. [Control of the terminal size](terminal.md#terminal-details-and-history) is separate from input access. For long text or a slow connection, [draft locally](terminal.md#compose-terminal-input) and check the destination before sending.

### Recognize the focused pane

Portico saves a name such as **Terminal 1** on the host using the first unused number across listed hosts. In a split, the pane header shows the host and saved name first, then the directory if space permits. A single pane can show the folder and program when its tab already shows the name. Drag a pane title to move it.

Click the terminal or the empty part of its title bar to type there. Dragging a divider keeps keyboard focus. Only the focused writable Ghostty terminal shows a cursor. An application can still hide it or choose a steady cursor. Opening search, drafting a message or leaving the browser hides the terminal cursor until focus returns.

When two [managed conversations](agents.md) on a host have the same name, a short ID distinguishes them in the sidebar, pane, quick switcher and recipient list. You can search by that ID. Switching to a file or agent never requests terminal input.

### Find and organize sessions

- **Reorder sessions** on desktop by dragging a row above or below another on the same host. The insertion line shows where it will land. In the session menu, choose **Move to top**, **Move up** or **Move down**. The host stores the order for all clients. A session's panes move together. New sessions can still appear above a session moved to the top.
- **Find** a session by its saved name, working directory or conversation title. When a recognized agent such as Codex or Pi publishes a title, the first line shows it and the second keeps the folder, program and saved name. The title comes from the foreground program's terminal title or status report and may depend on its settings. Without a title, the first line shows the folder and program as usual. Hover for more detail.
- **Rename** by clicking a pane title or choosing **Rename** in the session menu. Press Enter to save or Esc to cancel. Program titles sent over OSC 0/2 do not rename the session.

Right-click the sidebar or use **Refresh sessions** in the command palette to update the list.

## Switch sessions and run commands

Open **Quick switch** with **Ctrl+Shift+.** (the period key on Windows and Linux) or **Control+Command+K** (⌃⌘K on macOS). You can also click the button beside the sidebar search field. When the sidebar is hidden, look in the tab bar. Use these buttons while typing in an editor, draft or search field. These fields keep their own editing keys. On a phone, tap **… → Command palette** in a terminal.

Type several words to narrow the results. Choose a search mode or start the query with its prefix **inside Quick switch**. For example, type `>focus tab` and press Enter to move to the tab bar.

| Mode | Prefix | What to look for |
| --- | --- | --- |
| Sessions | Leave blank | A name, workspace, tab, host, conversation title, folder or program |
| Commands | `>` | Actions available for the current pane, including **Keyboard shortcuts** |
| Blocked | `!` | Sessions waiting for a response or reporting an error |
| Programs | `@` | Foreground programs |
| Files | `#` | [Files in the current Git repository](files.md#find-a-file-by-name) on desktop |
| Command history | `%` | Recent prompt lines in desktop Ghostty scrollback when available |

With an empty search, the previous pane appears first when available. Press Enter to return to it. Use ↑ and ↓ to select another result or Esc to cancel. If a selected result disappears during an update, choose again before pressing Enter. Opening a terminal keeps the page input setting.

### Customize keyboard shortcuts

**Quick switch** is the only workspace action with a default shortcut. In **Settings → Keyboard shortcuts**, filter by action, select a binding, choose **Modifier keys** and **Key**, then **Save**. You can assign direct shortcuts for frequent actions such as switching tabs, focusing a split, visiting the previous pane, searching a terminal or opening a draft. Labels follow physical US keyboard positions. The printed character on your keyboard may differ.

Choose **Disable** to remove a binding or **Restore default** for one action. **Modified only** lists your changes. **Reset defaults** restores the whole set. Changes apply across tabs for this site in the same browser profile and platform. They stay separate from shared workspace layouts.

If Vim, tmux or another program uses the same combination, select **Disable workspace shortcuts when the terminal has focus**. Portico then skips workspace actions in the terminal. The browser or operating system can still handle the key, and the terminal program might never receive it. The page input switch and local controls such as copy, paste and draft submission keep their own behavior.

If you previously used Ctrl+Shift+P, open **Quick switch** and type `>` for commands. For paths, use **Insert remote path** in the pane menu. The former path shortcut, Ctrl+Shift+Period, opens Quick switch on Windows and Linux. Ctrl+Shift+K (Command+Shift+K on Mac) is unassigned by default. The editor also disables its delete-line action on that combination to protect unsaved work.

![The program filter shows Codex sessions on two example hosts](assets/quick-switch.png)

## Organize sessions in workspaces

Put a web server and its logs side by side in a **Development** workspace and keep a test runner in a second tab. Switch projects and return to the same tab and pane.

### Arrange tabs and panes

A terminal, conversation or resource can sit beside any other kind of pane. Opening the same terminal again takes you to its existing view.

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

You can also choose **Move into current tab…** in a session menu, **Move pane…** or **Move to new tab** in a pane menu, or **Merge into current tab…** from a different tab's context menu. Pick a destination pane and direction. Esc cancels the operation. When a move crosses workspaces, confirm the transfer of the session. An empty source tab closes automatically.

To give a desktop workspace more room, choose **Enter focus mode** at the right of the tab bar or in the command palette. The sidebar and secondary controls disappear. Tabs, input lock and pending work stay accessible. Choose **More layout actions** for splits, pane history and zoom, including when a narrow window leaves little room. Choose **Maximize pane** to enlarge just the focused pane. **Exit focus mode** restores the toolbar and your previous sidebar visibility. Reloading clears focus mode.

The controls at the right end of the tab bar split or maximize the focused pane. Drag a divider to resize or double-click it for equal sizes. A number on the tab shows its pane count and a colored dot summarizes activity. See [a terminal, agent, diff and tree in one tab](assets/ade-host.png).

Each terminal pane has a **…** menu for terminal details, fitting, reconnecting, file transfers and layout actions. The copy button appears when you select text.

- **Open a new shell** with **+** on the tab bar. Run **New terminal here**, **Split right here** or **Split below here** to use the foreground program's directory. A folder's context menu offers **Open terminal here**. If the host reports a different starting directory, check it before enabling input.
- **Switch** by clicking a tab or pressing Left or Right while the tab bar has focus. If the tabs overflow, use the mouse wheel over the tab bar to browse them. A connected terminal follows the page switch immediately. Wait for synchronization before typing in a newly attached terminal.

#### Return to a previous view

- **Retrace your steps** with the two arrows beside the sidebar toggle. For example, leave a Git comparison to edit an agent reply, then check a terminal on another host. Go back twice to return to the comparison. Go forward to finish the reply. The commands **Go back to pane** and **Go forward to pane** show the destination and work even when the bar is too narrow for the arrows. Choose **Previous pane** in the command palette to switch between the two most recent panes.
- **History** follows open panes across tabs and workspaces in this browser page. Closing or hiding a view removes it from history. A new visit after going back starts a new path. The arrows leave the browser's own navigation and terminal key bindings alone.

#### Work from the tab bar

- **Name a tab** by double-clicking its title. Right-click to restore its automatic title. A split tab uses its first pane for the automatic title, so moving focus leaves the name stable.
- **Preview a tab** by hovering over its title. The numbered layout shows which pane was focused. Each row identifies a host, program or view, and the last known directory or file when available. Click a row or its number to jump straight to that pane. Browsing the card leaves the foreground terminal in control of the keyboard.
- **Use the keyboard** by choosing **Focus tab bar** from [Quick switch → Commands](#switch-sessions-and-run-commands). Hold Ctrl (Command on macOS) with Left or Right to preview other tabs without switching. Press Down to enter the pane list. Use Up and Down, then Enter, or press a number from 1 to 4. Esc returns to the tab.
- **Manage tabs** with Left and Right to switch, Home and End to jump to the first or last, Shift+Left and Shift+Right to reorder, F2 to rename and Delete to close. Enter focuses the selected pane.
- **Merge with the keyboard** by focusing the destination tab, then holding Ctrl (Command on macOS) and pressing Left or Right to focus another tab while keeping the destination open. Press Shift+F10 and choose **Merge into current tab…**. Esc returns focus to the tab.

Use **×** or Delete to close a tab. Ending a managed agent takes a separate action. See [what happens to hidden panes](terminal.md#return-to-a-hidden-terminal) if a terminal needs to sync when you return.

### Group sessions by project

![Portico with two workspaces, unassigned sessions and a development tab split between a web server and API logs](assets/workspaces.png)

1. In the desktop sidebar, select **Workspaces → New workspace** and enter a name. You can also keep using **Unassigned** without creating any workspaces. **Hosts** shows the original list and its host-specific ordering.
2. Drag a session onto a workspace or choose **… → Move to workspace**. Each session belongs to one workspace. Its open panes move together. The browser where you made the move switches to the destination and shows the moved terminal. If a tab also contains other sessions, those stay in the original workspace. Drag back to **Unassigned** to remove the association.
3. Click a workspace name or use the picker beside the tabs to switch workspaces. The arrow beside a name collapses its session list. Search also matches workspace and tab names. Opening a session jumps to its workspace unless you are filling an empty split. New shells join the current workspace.
4. In **Workspaces**, the line below a session shows its host and, for named or split tabs, its tab. Use **…** on the session to rename, close or delete it.
5. Use **…** on a workspace to rename it, manage browser-local **Layout presets…** or delete it. A preset opens fresh shells in saved directories and restores file trees, Git views, previews and split ratios. It skips agent conversations and stores no commands or credentials. Deleting moves sessions and open tabs to **Unassigned**. It leaves programs running.

All browsers signed in to the same Portico instance share workspace names, session membership, tabs, tab order and splits. Hiding a terminal removes it from the shared layout and leaves the session running. Each browser tab keeps its own selection, focus and collapsed groups. If another device removes the selected tab, you may see a different terminal. Check the target before typing.

Changes sync automatically. If a save fails, keep the tab open while it retries. If another device saved a conflicting layout, the service copy wins. To inspect the previous local layout before closing the tab, look for `porticoLayoutConflict` in the browser developer tools under Session Storage. Reapply any missing changes in the UI.

Top and bottom session bars show hosts. Use side navigation for the grouped list.

### Reopen a workspace from a template

On desktop, choose **Layout presets…** from a named workspace menu or search the command palette for **Workspace layout presets**. Enter a name and choose **Save workspace template**. The template keeps tab names and order, selected tab, pane focus, split proportions, hosts, shell directories and file views, including pinned Git comparisons. Empty panes and agent conversations are skipped. An unknown directory uses the host default.

- **Open new workspace** creates a separate workspace with fresh shells. If the name is taken, Portico adds a number. It never replays commands or starts agents. Check the hosts and directories in the list before opening.
- **Return to open workspace** switches back without starting anything. This browser tab remembers the last successful launch across reloads while the original tabs and panes remain together.
- **Retry** repeats the interrupted request using the same launch key, then continues with the remaining panes. Closing the dialog stops the next request. Check **Hosts** for shells already created or still starting before you launch again.

Templates stay in this browser. The workspace they create syncs like other workspaces. Deleting a template leaves its workspaces and sessions intact.

Clearing site data resets browser preferences and signs you out. The shared layout returns after sign-in.

## Recover after a disconnection

The pane keeps its last screen. Wait for the connection and input indicator before typing. With page input enabled, typing resumes automatically after the terminal reconnects. Portico never replays uncertain input. **Check the last command and its effects before trying it again.**

- **View draft** lets you copy unsent text or save attached files without enabling input, even after the process exits.
- If the host no longer lists the terminal, **Retry** checks the same host and terminal ID. **Close view** releases the last screen. **Undo** reopens the same address and restores its draft in this tab. None of these actions starts a shell.
- If a process exited normally, its last output and exit code may still be available. For connection timing and output limits, see [Terminal details](terminal.md#terminal-details-and-history).

### Automatic locking

Open **Settings → Security** and enter whole minutes from 0 to 480. Choose **Save**. Setting either value to 0 disables that timer. The settings stay in this browser. The input timer tracks this page. The screen timer uses activity across all pages sharing the login.

| Default idle time | Effect | How to resume |
| --- | --- | --- |
| 15 minutes | All terminal panes on this page become read-only. Output remains visible. | Select **Input locked**. |
| 60 minutes | Portico hides the workspace and expires this login. | Sign in with a password or fresh one-time code. Check the page input setting before typing. |

Both timers count from your last interaction. Typing, pointer movement, scrolling and touch count. Terminal output, agent progress and reconnects do not. If the screen timer is shorter, the screen locks first. Each login still lasts at most eight hours.

Leave the page open to recover unsent drafts after sign-in. Remote programs keep running. A transfer can stop during locking, so check the destination before retrying. If you use one-time codes, make sure you can obtain another one or [set a password](setup.md#sign-in-and-recovery) before leaving the device.

## Check progress and reply on a phone

1. Tap **Overview** in the session list or the activity icon at the top of a terminal. An amber dot means a task needs attention. Tap a task to inspect its output.
2. Tap the terminal name at the top left to return to the session list. Tap a session to switch to it. Terminals follow the page switch. Viewing progress leaves the software keyboard closed.
3. If locked, tap **Input locked** in the bottom bar. Tap **Write a message** to open the draft. Check the host and terminal above the draft. **Insert only** pastes the text. **Send with Enter** also submits it and can run a shell command. Close the box to keep a draft, then tap **Continue editing draft** when you return.

<p>
  <img src="assets/phone-overview.png" width="220" alt="Activity overview with a waiting task and a running task at 67%">
  <img src="assets/phone-terminal.png" width="220" alt="A single terminal with a progress indicator and Write a message at the bottom">
  <img src="assets/phone-reply.png" width="220" alt="Draft addressed to a specific host and terminal with Insert only and Send with Enter actions">
</p>

When the desktop terminal is taller than the screen, the phone follows the live line. Swipe to read older output and tap the down arrow to return. You can pan across wide lines. Opening a terminal on a phone leaves its size unchanged. Use **… → Fit to window** to request a resize.

The keyboard icon reveals terminal keys, arrows, Esc, Ctrl combinations, **Insert** and **Paste**.

Phones show one pane at a time. Arrange workspaces, tabs and splits on desktop. Choose **Workspaces** in the session list to browse groups created on another device. Opening a different pane in an existing split leaves the desktop selection alone.

To start a terminal on a phone, use the host row. Create tasks from **Tasks**. For a managed conversation, check the host, directory and requested action before [answering an approval](agents.md#run-and-review).

On a secure connection, use **Install Portico** in the browser menu when available, or **Add to Home Screen** on a phone. The installed app opens the same gateway in its own window. It still needs a network connection. Sign in if prompted.
