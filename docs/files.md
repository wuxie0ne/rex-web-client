# Files and Git

[Documentation](README.md) · [Daily work](guide.md) · [Transfers](#file-transfers) · [Editing limits](#file-operations-and-limits)

Choose a view based on how long you need the file. Before writing, check the host and path in that view. The inspector can browse a different host from the focused terminal.

| Goal | Start here |
| --- | --- |
| Find a file in the current repository | Open [Quick switch](guide.md#switch-sessions-and-run-commands) and enter `#` followed by part of the path. |
| Read or edit a file without changing the split | Choose **Files** in the tab bar. |
| Keep a tree or a diff beside a terminal | Use **Open file tree in pane** or **Open Git changes in pane** in the terminal’s **…** menu. |
| Skim a file without keeping a new pane | Focus a file in a tree or working diff and press **Space**. |

## Find a file by name

On desktop, focus the terminal, conversation or working file pane and open [Quick switch](guide.md#switch-sessions-and-run-commands). Choose **Files** or type `#`. Check the host and repository above the results. The search uses the active pane's working directory even if the inspector was last browsing a different machine.

Type `#auth/token:42` to find a path such as `src/auth/handlers/token.py` and jump to line 42. Spaces can also separate fragments. A literal filename ending in `:42` takes precedence. Use ↑ and ↓ to choose a result.

- **Enter** opens the file in the inspector, reusing any unsaved copy there. Press **Esc** to leave a floating inspector.
- **Shift+Enter** opens a read-only file pane. An existing pane for this path and host is reused. You can also keep a clean file from the inspector with **Open in pane**. This carries the visible source line across. Markdown line jumps use the source view.

Search covers tracked paths and new files Git does not ignore. The switcher displays up to 50 matches. Narrow your query for more. When the list is incomplete or a host lacks search support, use **Files** to browse. A listed file may have moved or been deleted. For a fixed commit comparison use its file list to stay on the recorded revision.

## Inspect without rearranging the tab

On desktop the folder and Git buttons sit beside the split controls, even with the sidebar closed. Click the active button again to return to the pane. The Git button and **Inspect Git changes for current pane** in the command palette always show the working tree for that pane, even after a workspace or task review. To keep changes against a task's starting commit, use [Review changes](tasks.md#review-a-task) on the task.

With multiple panes or limited space, the inspector floats over the workspace. Its heading identifies the source pane. In a narrow inspector, use **File tree** to return from the reader. Use Left and Right on the inspector tabs to switch between Files, Changes and Details.

Press **Esc** inside the floating inspector to return to the source. Changing panes also dismisses the overlay. The editor keeps its unsaved text. To keep both panes accessible, use the pin button to **Dock beside panes**. Choose **Float over panes** to restore the terminal space. This choice lasts for the current page. **Open in a separate pane** keeps a resource in the workspace on its own host and path.

## Keep files and changes beside a terminal

In the pane’s **…** menu, choose the view you want to keep.

- Choose **Open file tree in pane**. Use the arrow keys to browse and Enter to expand a folder or open a preview. Markdown, text and images stay read-only. **Open in editor** takes you to Files for editing. You can also open a clean file from the inspector in its own pane.
- To read several files next to a running terminal, turn on **Preview** in that tree. Click a file or move with the arrow keys to reuse the preview. Double-click, press **Enter** or choose **Open in pane** to keep one separately. **Esc** in the tree closes its preview. With Preview off, clicking a file opens its own pane as usual.
- To skim files without changing the split, focus a file in the tree and press **Space** or choose **Quick Look**. **↑** and **↓** move through the files already visible in the tree. Press **Space** or **Esc** to return to the current file, or **Enter** to keep it in a pane. Quick Look shows plain source text and images.
- Choose **Open Git changes in pane**. Select a file to see its diff. **Refresh** reads the latest changes. Press **Space** on a working file to skim its current contents while keeping the diff in place. **Preview in pane** opens the working file alongside the diff. Comparisons between two commits keep both endpoints fixed and omit the working file actions. Use [task review](tasks.md#review-a-task) for comments and checkpoints.

A new view uses an empty pane, splits the current pane when space permits, or opens a tab. Each view stays on its original host and path when you switch terminals or change directories. Drag the title to move or swap panes. Use [Quick switch](guide.md#switch-sessions-and-run-commands) to find open views. On a phone, use the sidebar to switch views without changing the desktop split.

When you switch tabs, the browser remembers expanded folders, the selected diff, preview settings and reading positions for up to 32 recently hidden resource panes. It reads the current files when you return. These positions stay in the current page and clear on reload or sign-out.

## Browse and edit files

**Files** starts in the pane's working directory or falls back to the account's home. Enter an absolute or relative path, filename or `~` and press Enter. You can switch hosts independently of the terminal.

Local and remote connections support the same file operations. Confirm the displayed host and full path before a save, rename, transfer or deletion. A disconnect during a write can leave its outcome uncertain. Refresh before retrying.

- **Layout** — On desktop, **Files**, **Changes** and **Details** share one resizable panel. Switching tabs keeps the panel width, expanded view and current folder. Opening a file makes room for the editor alongside the tree. Drag either divider to resize and double-click to reset. On a phone, the tree and file contents appear separately.
- **Navigation** — Folders load on demand in pages of 80. Search filters the current directory. Open up to ten tabs. Older non-editing tabs are reused first. Each tab keeps its host and path when you switch the tree to another host.
- **Editing** — Click the pencil for CodeMirror syntax highlighting, line numbers, undo, indentation, wrapping and search. Use Ctrl/Cmd+F to find and Ctrl/Cmd+S to save. A dot marks unsaved edits. Drafts survive tab switches within Files and layout changes. Refreshing or closing the page discards them.
- **Preview** — Markdown opens rendered. Switch to source or preview the draft. Relative links stay on the file's host. External HTTP(S) links open on click. Raw HTML and automatic image requests are disabled. Downloads use the saved version.
- **Images** — PNG, JPEG, GIF and WebP files up to 12 MiB are identified by signature. Click to toggle original size and fit. Download larger images. SVG is never executed as a web image.

## Review a diff and collect comments

Use **Changes** for the focused pane’s uncommitted work. For work committed since a task began, start with [Review changes on the task](tasks.md#review-a-task).

- Click either line number on an unchanged line to open its current location in Files. Deleted lines have only a previous location. You can comment on them, but the editor cannot open them in the working file.
- In the desktop Files editor, select a range or place the cursor on a line. Right-click or open the command palette and choose **Show selected lines in working tree diff**. Portico checks the current pane’s repository and the saved file contents. When every selected line appears on the working side, **Quote** uses the highlighted range. Otherwise the diff opens without a line reference. The palette also offers **Quote selected lines into draft** directly from the editor.
- Mark a file **Viewed**. Refresh after another edit. An amber dot indicates a newer version. **Compare with last review** compares the current file with the text you marked. **Show full diff** returns to the selected Git base. A tab remembers the latest 32 viewed UTF-8 text files up to 128 KiB each, in memory until reload or sign-out. A refresh of the page retains only the markers. Diffs stop at 256 KiB.
- Click **+** on a line, enter a comment and press Enter. From the keyboard, Tab to a line's **+** button and use Up, Down, Home or End to move between lines. Enter opens the comment field and Esc cancels it. Click the comment count to see the queue, including comments outside the current hunk. A deletion uses the previous version’s line numbers. The queue stays with the original task, host, terminal block and repository in this browser tab.
- You can switch to Files, another patch or a different pane while writing. Return to the same pane and review scope to resume. The page remembers recent reading positions and restores an unfinished comment on the same file version and comparison base. After a rewrite, commit or deletion, expand **Unfinished comments** to copy the text and choose a new line. Press Enter to save a comment to the queue before reloading the page or signing out. Finish editing a queued comment before collecting the review.
- Enable page input, focus the intended terminal and choose **Send review to draft**. Review the draft before submitting it. If the terminal has moved to a different directory, return to the repository first. No comment is submitted automatically.

## File transfers

On desktop, open **File tree** panes on two different hosts side by side. Drag one regular file onto a directory in the other pane, or onto blank tree space for its root. Check both host IDs and paths before choosing **Copy**. Files in the inspector can also be dragged to a tree pane. The destination receives only the file contents under the same name. Existing entries are never overwritten. Directories, symlinks, permissions and timestamps are excluded. Avoid changing the source during transfer. The gateway checks the listed size but a same-size edit can go undetected.

In a desktop pane’s **…** menu, choose **Upload to working directory** to select local files. **Download from working directory** asks for a single filename in that directory. The host supplies the directory from the foreground process or its child shell. If neither is available, the shortcut stops. Use **Files** on a phone or to specify a path.

**Files → Transfers** collects tasks across hosts and panes in this browser tab. The badge counts pending tasks and flags failures. Check the current stage and average speed, cancel a task with **×**, or clear finished entries. The list retains up to 40 records. Three tasks can run at once. Others wait in the queue.

Targets stay fixed when you change sessions, close panes or hide Files. Refreshing, closing the browser tab or signing out interrupts transfers and clears the list. The final commit cannot be canceled. Terminal input locks do not restrict file operations. Downloads over 64 MiB (16 MiB on narrow screens) go directly to the browser download manager. The same applies if buffering another file would exceed 128 MiB (32 MiB on narrow screens) across active downloads and recent Blob URLs in this tab. Monitor or cancel these downloads in the browser. These thresholds govern file payloads, not total browser memory.

For a path instead of a copy, [insert a remote path or attach a local file to a draft](terminal.md#insert-files-and-paths).

## File operations and limits

Right-click a folder to create a subfolder. Right-click a file to open it, copy its absolute path or download it. The blank tree area targets the current directory. Rename uses `renameat2` with `RENAME_NOREPLACE`. Clean tabs follow the new path. Pending edits or saves block conflicting operations.

**Permanent deletion cannot be undone.** Verify the host and full path before confirming. Directory removal deletes contents recursively without following symlinks or crossing mount points. Errors or interruptions can leave a partially deleted tree. Refresh to check. Identity checks cannot rule out simultaneous external renames.

For uploads, verify the destination first. Progress advances after each 256 KiB chunk is acknowledged. The target filesystem must support `O_TMPFILE`. The anonymous temporary file gets its name only at commit, without replacing an existing entry. If you disconnect during commit, refresh to check the result.

Editing requires a writable UTF-8 regular file owned by the account, with one hard link and a maximum size of 128 KiB. Uniform CRLF endings are preserved. Mixed endings become LF. A version conflict keeps the draft and shows the on-disk content for manual merging.

Saving prepares a complete file in the same directory, preserves ordinary permission bits, rechecks the version and replaces the file atomically. An external writer can still race the final check. ACLs and extended attributes are not copied.

These operations require Linux `openat2` and `/proc/self/fd`. The path bar resolves real paths. Writes do not follow symbolic links. Special files, `/proc`, `/sys`, `/dev` and filenames containing backslashes are excluded.
