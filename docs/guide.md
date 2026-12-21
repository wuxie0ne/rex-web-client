# Using Rex Web

[Home](../README.md) · [Setup](setup.md) · [Transfers](#file-transfers) · [Editing](#browse-and-edit-files)

## Open a terminal

Click a session to open its pane and enable input. To watch without typing, right-click the session or use **… → Open read-only**. On desktop, the menu appears on hover, focus or selection. Touch devices always show it.

Each connection starts read-only. Only the host, session and block you choose receive the input request. A blue border, lock and **Enable input** button mark read-only panes. If you type or paste while locked, enable input and try again. **Refreshing or reconnecting restores read-only mode and never replays input.** If the connection drops while typing, check the last command before sending it again.

- **Create** a shell with the **+** beside a host. The global **+** and **New terminal** use the last focused host, initially the local one. Rex assigns the name.
- **Reorder sessions** by dragging a row above or below another on the same host. The insertion line shows where it will land. In the session menu, choose **Move to top**, **Move up** or **Move down**. Rex stores the order for all clients. A session's panes move together. New sessions can still appear above a session moved to the top.
- **Find** a session by its Rex name, working directory or conversation title. When a recognized agent such as Codex or Pi publishes a title, the first line shows it and the second keeps the folder, program and Rex name. The title comes from the foreground program's terminal title or status report and may depend on its settings. Without a title, the first line shows the folder and program as usual. Hover for more detail.
- **Rename** by clicking a pane title or choosing **Rename** in the session menu. Press Enter to save or Esc to cancel. Program titles sent over OSC 0/2 do not rename the session.
- **Close view** disconnects a pane and leaves its session running. Select **Undo** or run **Reopen closed view** to restore it read-only. The tab remembers up to eight closed views and can recreate a nearby split when there is space.
- **Close session…** asks for confirmation and briefly keeps the programs available for undo. Choose **Undo** in the message within about 49 seconds. Keep the page and connection open. If the connection fails before confirmation, refresh the list to check the result.
- **Delete session…** permanently terminates every window and program in the session after confirmation.

### Switch sessions and run commands

Click the shortcut at the right end of the session search field. On phones, tap the command icon. The host icon beside the pane title opens the command palette directly. Use Ctrl on Windows and Linux or Command on macOS.

| Shortcut | Action |
| --- | --- |
| Ctrl+Shift+K | Find a session, host, conversation title, folder or program |
| Ctrl+Shift+P | Run a command in the current workspace |
| Alt+Backquote | Return to the previous session |
| Ctrl+Shift+Period | Insert paths into a writable terminal |

Type several words to narrow the results. Use the **Programs** tab or prefix the query with `@` for foreground programs. Use **Commands** or `>` for actions. The palette shows commands available for the current pane. Use the arrow keys to select, Enter to open and Esc to cancel. A newly opened result starts read-only. Shift+Enter enables input. Focusing a pane already on screen keeps its current access. Your browser or desktop may reserve some shortcuts.

![The program filter shows Codex sessions on two example hosts](assets/quick-switch.png)

## Arrange the workspace

Run **New terminal here**, **Split right here** or **Split below here** to create a new shell on the same host in the foreground program's directory. A folder's context menu offers **Open terminal here**. If Rex reports a different starting directory, check it before enabling input.

On desktop, you can also split horizontally or vertically and choose another pane. View up to four terminals across hosts. Drag a divider to resize, double-click to equalize, or maximize one pane to focus. Splits belong to the browser and leave the native Rex layout intact.

The browser remembers desktop splits, ratios and focus per site. A refresh restores the tab's layout read-only. A new tab uses the last saved layout. Clearing site data removes these preferences. Switching sessions keeps up to three hidden panes on desktop or one on narrow screens streaming read-only for up to 90 seconds. This uses background bandwidth. Other visible splits retain their input settings.

On mobile, tap a session for a full-screen pane and use the top-left control to return. The touch bar offers Enter, arrows, Esc and Ctrl combinations reserved by browsers. Compose text with the mobile input field, then tap **Insert**. Changing pages leaves remote jobs running.

### Compose terminal input

With input enabled, click the pencil beside the input switch or next to the mobile input field. Type, paste or dictate in the native text box. Enter adds a line. **Insert only** pastes the draft into the terminal. **Send with Enter** (Ctrl+Enter or Cmd+Enter) also presses Enter. In a shell, this can run commands. Esc closes the dialog and keeps the draft. A dot on the pencil means there is a draft to resume.

Drafts stay in this tab's memory. They follow their original host, session and pane across switches, reconnections, sign-in after expiry and undo. The tab keeps up to 16 drafts for disconnected panes, including the text selection and pending attachments. Sending clears that draft. Reloading the page or signing out clears them all.

In the terminal itself, Shift+Enter and Ctrl+Enter insert a bracketed line break when supported. Otherwise they send an extended Shift+Enter sequence that the foreground program must recognize.

### Insert files and paths

- **Remote paths** — Choose the folder icon inside the text box or **Insert remote path** from the pane menu. Check multiple files and folders. If Rex returns a partial listing, type a filename prefix to search the full directory. Click a folder name to enter it, or use **This folder**. Choose **Relative** or **Absolute**, then **Insert**. Ctrl/Cmd+Enter also inserts the selection. If the shell changed directory, select again or use absolute paths.
- **From Files** — Drag a remote entry to a writable terminal on the same machine to paste its absolute path. Drop it on the pencil or hold Shift to put it in a draft. The context menu offers both actions. Paths are quoted for a POSIX shell. Inserting a path does not press Enter.
- **Local files** — Use the paperclip, paste files into the text box or drag them from your desktop to the pane. Remove unwanted items before confirming. **Insert only** and **Send with Enter** upload to randomly named files in the target host's `/tmp` (`/var/tmp` on HTTPS hosts to accommodate Rex's free space requirement), then append the paths in selection order. You can cancel while uploading. If a transfer fails, no paths are inserted. Files already uploaded remain on the host and can be reused by the draft. Check **Files** for transfer results and delete temporary files when finished.

If the pane disconnects during upload, check the destination and review the draft before trying again. A tab that lost focus during upload asks you to confirm when you return.

### Preferences

Choose English or Simplified Chinese at sign-in or in **Settings → Language**. Each browser remembers its choice. Switching languages preserves drafts and connections. Names, paths, program messages and terminal output stay in their original language.

In **Settings → Preferences**, choose navigation on any edge, comfortable or compact spacing, font, size, line height and colors. Top and bottom tabs scroll horizontally. JetBrains Mono ships locally for Latin text. Other scripts use system fonts. Automatic rendering prefers WebGL 2, avoids known software renderers and falls back to DOM if initialization or context recovery fails. You can select a renderer manually.

The latency indicator samples visible panes about every 12 seconds, including read-only panes. It measures the round trip from browser through Rex Web to the Rex control connection, including scheduling. Program echo and drawing take additional time. A dash means no sample or a timeout. Hidden panes pause sampling.

Cursor motion defaults to smooth. Choose a spring effect or turn motion off. Animation follows positions received from the host, including some inverse-cell cursors in Pi. Input and IME composition proceed independently. Read-only panes, scrollback and reduced-motion settings use the native cursor.

### Scrollback and full-screen apps

Use **Settings → Preferences → Scrollback lines** to keep 5,000 (default), 10,000 or 50,000 lines per pane in the browser. Larger buffers use more memory, especially with wide terminals and multiple splits. Lowering the limit can immediately discard older lines. Raising it cannot retrieve history the server no longer supplies.

- **Read earlier output** with the wheel or a vertical swipe. Incoming lines keep your place until older lines fall out of the buffer. Use the down arrow in the pane toolbar to jump to live output. Touch scrolling respects reduced motion and leaves mouse-aware applications in control when input is enabled.
- **Insert a line break** in a terminal chat with Shift+Enter or Ctrl+Enter. Rex Web pastes a newline when the program enables bracketed paste. Otherwise it sends the extended Shift+Enter sequence, which requires support from the program. Enter alone keeps its usual behavior.
- **Find text** in the active buffer with Ctrl+Shift+F (Command+Shift+F on macOS), the search icon or the pane menu. Press Enter or Shift+Enter to move between matches and Esc to close. On mobile, use the read-only strip or the touch key bar. Ctrl+F still goes to the terminal.
- **Full-screen programs** such as Vim can use a separate, alternate screen. The application controls its own history. Browser search sees only the active buffer. Enable input to navigate inside the application. When reconnecting inside a full-screen app, Rex Web also restores the underlying shell history if the snapshot contains it and it fits the decoder limits. For an inline Codex session, start `codex --no-alt-screen`.

### Animated terminal output

Start with **Renderer → Auto**. In a pane where repeated WebGL draws of dense true-color block rows are slow, Auto switches to the DOM renderer for the rest of the connection. This keeps the PTY running. A manual renderer selection takes precedence. Try **DOM** if a particular driver struggles with animated text. This affects drawing, not network bandwidth or the application's frame rate.

### Overview and sizing

**Overview** groups panes by host and puts blocked work first. Select a status to filter, then choose a pane or use **Next waiting pane**. The badge and page title count blocked panes, including those with a blocked child. Session order in the sidebar stays as you arranged it.

![Activity by host with blocked work first and progress for running tasks](assets/activity.png)

Status comes from [Rex program reports](https://www.superlogical.com/rex/docs/build/program-status) and terminal progress events. Authorization, question and sign-in requests have separate labels. Missing reports appear as unknown. A terminal bell briefly highlights its row.

The bell in Overview enables background notifications for this browser. Allow notifications when prompted. While the tab is hidden, newly blocked, completed and failed tasks can trigger generic alerts. Terminal notification events also produce a generic alert. No terminal text, host label, path or task title appears in the notification. Click the alert to locate the pane. Browser and operating system settings affect delivery.

Visible pages and hidden pages with notifications enabled share one status control connection per host. Updates are batched for about 180 ms. After 45 seconds without relevant events, the service checks a snapshot. Host configuration is checked about every 20 seconds. If the subscription fails, the browser uses HTTP while retrying. The last subscriber leaving closes the connection. These subscriptions cannot send terminal input.

Read-only panes retain the program's size and allow scrolling. Desktop input enables automatic fitting by default. On mobile or with auto-fit off, choose **Fit to window**. If another client owns sizing, Rex Web keeps the existing dimensions and leaves the queue. Disabling input releases sizing control. Other clients can still type independently.

### Terminal details and history

Choose **Terminal details** in the pane menu or command palette. The size row shows who controls the terminal. Use **Take control** to resize it to this pane or **Release control** to let another client manage it. The size owner can share the light or dark scheme with programs. Disable **Sync theme when controlling size** under Preferences to keep changes local.

**Listening ports** lists TCP addresses reported by Rex for processes in this terminal. A count appears on wider pane toolbars. Copy an address or refresh the list from the dialog. A loopback address belongs to the machine running the terminal. The web client does not start a tunnel or probe the listener. An HTTP shortcut is offered only for a matching non-loopback IP on the local Web host. A service may still require TLS or another protocol.

**Copy screen** uses the visible browser viewport. **Copy history**, TXT, HTML and VT use the screen and scrollback retained by the Rex server, up to 32 MiB. VT contains terminal escape sequences. Inspect a file before replaying it. Clipboard access requires browser permission.

When the current program has a recovery record, **Resume available** indicates what Rex reported. Rex Web leaves the choice to resume a program to the user.

## Keyboard, mouse and clipboard

- Right-click a terminal to copy, paste, select all or split. If the program captures the mouse, right-click the title bar. Shift + right-click opens the browser menu. Use the arrow keys, Enter and Esc in menus. Text inputs and touch long-press keep platform behavior.
- Hold Shift while dragging (Option on macOS) for a local selection. Use Ctrl+C, Command+C on macOS, or the copy button. Without a selection, Ctrl+C reaches the terminal. Clipboard operations require browser permission.
- While the page is focused and visible, programs in the active writable pane can use OSC 52 to write text to your clipboard without a mouse selection. This supports shell tools such as `yank`, editor commands and Pi drag selection. Rex Web ignores OSC 52 clipboard reads. The remote program supplies the text, so check it before pasting into a shell.

## Paste screenshots

Use a local pane or a host with SSH file access. With input enabled, paste a PNG using Ctrl+V or Command+V. The attachment goes to the pane's host. Keep the same foreground program active until the paste completes.

- **Codex** — Wait for its input field. Rex Web checks the process and bracketed paste mode, saves the PNG, rechecks the PID and performs one bracketed paste. Look for `[Image #1]`. Backspace removes it. Press Enter yourself to submit.
- **Pi** — Confirm path insertion and ask Pi to use its read tool on the file.
- **agy** — Confirm insertion and check for the media attachment indicator.

Rex Web never starts or restarts these tools or stores model credentials. Attachments are limited to 12 MiB and 32 million pixels. Each host stores them outside the project in `/run/user/<uid>/rex-web-attachments`. Later pastes remove `clip-*.png` files older than 24 hours. Copies managed by other programs have their own lifecycle.

### Inline images

Pi can send [Kitty graphics commands](https://sw.kovidgoyal.net/kitty/graphics-protocol/) for direct, chunked PNGs, replay by ID and deletion. Reconnection restores static images positioned by row and column when present in the [pinned Ghostty snapshot format](https://github.com/ghostty-org/ghostty/blob/18a63623ef8699cfe2c98e1c001935613c9d362d/src/terminal/snapshot/snapshot.ksy). The browser never opens paths from terminal output to recover an image.

Each pane caches up to 24 images and 32 million pixels total. An additional index holds up to 8 MiB of Base64 text per pane to reuse identical PNGs when an application retransmits them during scrolling. This saves decoding work in the browser. The full data still travels over the connection. Live PNGs are limited to 12 MiB each. Animation, relative or virtual placement, complex cropping, multiple placements per image and complete image scrollback are unsupported.

## File transfers

Use the up arrow on a pane to select local files. The down arrow asks for a single filename in that pane's current directory. The host supplies the directory from the foreground process or its child shell. If neither is available, the shortcut stops. Use **Files** to specify a path.

**Files → Transfers** collects tasks across hosts and panes in this tab. The badge counts pending tasks and flags failures. Check the current stage and average speed, cancel a task with **×**, or clear finished entries. The list retains up to 40 records. Three tasks can run at once. Others wait in the queue.

Targets stay fixed when you change sessions, close panes or hide Files. Refreshing, closing the tab or signing out interrupts transfers and clears the list. The final commit cannot be canceled. Terminal input locks do not restrict file operations. Local and SSH downloads over 64 MiB (16 MiB on narrow screens) go directly to the browser download manager. The same applies if buffering another file would exceed 128 MiB (32 MiB on narrow screens) across active downloads and recent Blob URLs in this tab. Monitor or cancel these downloads in the browser. These thresholds govern file payloads, not total browser memory.

### HTTPS without SSH

In **Files**, enter an existing upload directory. It defaults to the current working directory or `~`. After upload, the download field contains the target path. You can also enter an absolute or home-relative file path such as `~/src/README.md`.

Native transfers support single regular files up to 64 MiB. Wildcards, directory archives and screenshot paste are unavailable. Rex Web stages data in `/var/tmp` and downloads also use browser memory. Rex may require at least 2 GiB of free space at the destination.

Transfers use a temporary `rex-web-transfer-*` session with a Rex FS block and `rex.data.bytes.v1`. They send no terminal input. If a control connection fails, check for a leftover session before removing it. Progress separates browser and Rex stages. The download estimate uses archive bytes and verification finishes before browser delivery.

Rex Web serializes the preflight check and upload for the same HTTPS origin and literal path within one server process. Existing filenames fail the check. Other paths to the same file (including home-directory aliases), other server instances and external writers are outside this lock. Another process can create a file after that check and Rex may overwrite it. Canceling cannot guarantee rollback of bytes already delivered. Remote Rex determines path resolution, permissions and symlink behavior.

## Browse and edit files

For an HTTPS-only host, open a terminal and select **Files → Folders**. The **Rex · Read-only** tree supports browsing, path insertion, preview and download. Use an absolute path or a path under `~/`. If a listing is truncated, type a name prefix to narrow it. Choose **Transfer** to return to native transfers. Remote Rex resolves symbolic links and enforces file permissions.

The local host and SSH-enabled hosts provide editable directory access under the connected OS account. **Files** starts in the pane's working directory or falls back to the account's home. Enter an absolute or relative path, filename or `~` and press Enter. You can switch hosts independently of the terminal.

- **Layout** — With side navigation, the tree sits below the session list. With top or bottom tabs, the tree and editor share the right panel equally by default. Drag dividers to resize and double-click to reset. Return to **Terminal** to restore hidden splits. Mobile shows the tree and file contents separately.
- **Navigation** — Folders load on demand in pages of 80. Search filters the current directory. Open up to ten tabs. Older non-editing tabs are reused first. Each tab keeps its host and path when you switch the tree to another host.
- **Editing** — Click the pencil for CodeMirror syntax highlighting, line numbers, undo, indentation, wrapping and search. Use Ctrl/Cmd+F to find and Ctrl/Cmd+S to save. A dot marks unsaved edits. Drafts survive tab switches within Files and layout changes. Refreshing or closing the page discards them.
- **Preview** — Markdown opens rendered. Switch to source or preview the draft. Relative links stay on the file's host. External HTTP(S) links open on click. Raw HTML and automatic image requests are disabled. Downloads use the saved version.
- **Images** — PNG, JPEG, GIF and WebP files up to 12 MiB are identified by signature. Click to toggle original size and fit. Download larger images. SVG is never executed as a web image.

### File operations and limits

Right-click a folder to create a subfolder. Right-click a file to open it, copy its absolute path or download it. The blank tree area targets the current directory. Rename uses `renameat2` with `RENAME_NOREPLACE`. Clean tabs follow the new path. Pending edits or saves block conflicting operations.

**Permanent deletion cannot be undone.** Verify the host and full path before confirming. Directory removal deletes contents recursively without following symlinks or crossing mount points. Errors or interruptions can leave a partially deleted tree. Refresh to check. Identity checks cannot rule out simultaneous external renames.

For uploads, verify the destination first. Progress advances after each 256 KiB chunk is acknowledged. The target filesystem must support `O_TMPFILE`. The anonymous temporary file gets its name only at commit, without replacing an existing entry. If you disconnect during commit, refresh to check the result.

Editing requires a writable UTF-8 regular file owned by the account, with one hard link and a maximum size of 128 KiB. Uniform CRLF endings are preserved. Mixed endings become LF. A version conflict keeps the draft and shows the on-disk content for manual merging.

Saving prepares a complete file in the same directory, preserves ordinary permission bits, rechecks the version and replaces the file atomically. An external writer can still race the final check. ACLs and extended attributes are not copied.

These operations require Linux `openat2` and `/proc/self/fd`. The path bar resolves real paths. Writes do not follow symbolic links. Special files, `/proc`, `/sys`, `/dev` and filenames containing backslashes are excluded.
