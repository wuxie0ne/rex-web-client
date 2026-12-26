# Terminal input, output and recovery

[Documentation](README.md) · [Open a terminal](guide.md#open-a-terminal) · [Keyboard shortcuts](guide.md#customize-keyboard-shortcuts) · [Files and Git](files.md)

Check the host, focused pane and page input switch before typing. The same switch covers all terminals on this browser page. For a slow connection, write in the local draft first. If the connection drops, [check what reached the host](guide.md#recover-after-a-disconnection) before trying again.

## Compose terminal input

With input enabled, click the pencil in the terminal toolbar on desktop or tap **Write a message** on a phone. Type, paste or dictate in the native text box. Enter adds a line. **Insert only** pastes the draft into the terminal. **Send with Enter** (Ctrl+Enter or Cmd+Enter) also presses Enter. In a shell, this can run commands. Esc closes the dialog and keeps the draft. A dot on the pencil means there is a draft to resume.

Type `@` after a space or at the start of a line to find files from the terminal's host. For example, type `@src/` to browse a subdirectory. Use Up and Down to highlight a path. Tab continues into a directory without spaces. Enter or a tap replaces the lookup with a shell-quoted path. Shift+Enter adds a line while suggestions are visible. Esc dismisses suggestions first. If the directory changes during selection, pick the file again. A file reference from the inspector includes the `@` prefix and any selected line range.

Drafts stay in this browser tab's memory. They follow their original host, session and pane across switches, reconnections, sign-in after expiry and undo. The browser tab keeps up to 16 drafts for disconnected panes, including the text selection and pending attachments. Sending clears that draft. Reloading the page or signing out clears them all.

When you switch desktop tabs in the middle of an edit, returning to the same pane reopens the input box at your selection once input is available. Clicking the terminal itself before switching makes the next visit focus the program. A disconnection or input lock clears this focus preference. After reconnecting, choose **Continue editing draft**.

With the latency indicator enabled, two samples of at least 120 ms highlight the pencil button. Wide panes also show **Edit locally**. A brief underline on the pencil button means the browser has sent input. Check the program output for confirmation.

## Insert files and paths

- **Remote paths** — Choose the folder icon inside the text box or **Insert remote path** from the pane menu. Check multiple files and folders. If the list is clipped, type part of a filename to search the full directory. Click a folder name to enter it, or use **This folder**. Choose **Relative** or **Absolute**, then **Insert**. Ctrl/Cmd+Enter also inserts the selection. If the shell changed directory, select again or use absolute paths.
- **From Files** — Drag a remote entry to a writable terminal on the same machine to paste its absolute path. Drop it on the pencil or hold Shift to put it in a draft. The context menu offers both actions. Paths are quoted for a POSIX shell. Inserting a path does not press Enter.
- **Local files** — Use the paperclip, paste files into the text box or drag them from your desktop to the pane. Remove unwanted items before confirming. **Insert only** and **Send with Enter** upload to randomly named files in the target host's `/tmp`, then append the paths in selection order. You can cancel while uploading. If a transfer fails, no paths are inserted. Files already uploaded remain on the host and can be reused by the draft. Check **Files** for transfer results and delete temporary files when finished.

If the pane disconnects during upload, check the destination and review the draft before trying again. A tab that lost focus during upload asks you to confirm when you return.

## Keyboard, mouse and clipboard

For a reliable copy, drag to select and check that **Copy** is enabled in the pane’s **…** menu. Use it or press Ctrl+Insert. In a mouse-driven app, hold Shift while dragging in Ghostty, including on macOS. The pane’s **Terminal details → How to copy and paste** provides a quick reminder.

| Task | What to do |
| --- | --- |
| Select terminal text | Drag over text. Portico only copies when you ask. If the app handles mouse input, use Shift + drag. A highlight inside Vim, tmux or another TUI belongs to that app. |
| Copy a Web selection | Use the copy button, **… → Copy**, Ctrl+Insert or ⌘C. Ctrl+Shift+C also works if the browser passes it through. These copy shortcuts never send an interrupt. |
| Use Ctrl+V | In the terminal, Ctrl+V goes to the foreground program. In Vim normal mode it starts Visual Block selection. |
| Use Ctrl+C | With a Web selection it copies. Without one it sends the interrupt key to the program. This includes a TUI with only its own selection highlighted. |
| Right-click | With a Web selection or ordinary shell, open the Portico menu. Without a Web selection, a writable program tracking the mouse receives the click. Alt + right-click or **…** opens the Web menu in either case. Shift + right-click leaves the menu to the browser. |
| Paste into a writable terminal | Press Ctrl+Shift+V or ⌘V, or choose **Paste**. Other platform shortcuts work if the browser emits a paste event. Multiline text asks for confirmation unless the app has enabled bracketed paste. A trailing newline can execute a command. |
| Copy output without selecting | Choose **Copy screen** for visible text or **Terminal details → Copy history** for available scrollback. Read-only panes allow copying. |
| Paste on a phone | Use **Write a message**, long-press in the text box and choose the system paste action. Review before inserting or sending. The terminal key bar’s **Paste** button goes directly to the terminal. Its Ctrl+C and Ctrl+V buttons send control characters to the program. |
| Copy or paste in a draft or editor | Use the usual text field shortcuts. A draft holds pasted files until you confirm. Vim and tmux use their own registers or buffers for internal copy and paste. |

Browser permissions can block menu clipboard access. Use the system paste shortcut if reading the clipboard is denied. Text from the active, focused, writable terminal can also reach the clipboard through OSC 52, for example from a configured editor, a shell tool or Pi. Portico ignores OSC 52 read requests. Inspect clipboard contents before pasting into a shell.

## Paste screenshots

With input enabled on a local or HTTPS host, paste a PNG directly into the terminal with Shift+Insert, ⌘V or **Paste**. Keep the destination pane focused and the same foreground process active. For an ordinary shell or another program, paste the file into **Write a message** to review it and insert a file path instead.

- **Codex** — Wait for its input field. Portico checks the process and bracketed paste mode, saves the PNG, rechecks the PID and performs one bracketed paste. Look for `[Image #1]`. Backspace removes it. Press Enter yourself to submit.
- **Pi** — Confirm path insertion and ask Pi to use its read tool on the file.
- **agy** — Confirm insertion and check for the media attachment indicator.

Pasting an image never starts or restarts these tools. Portico does not store model credentials. Attachments are limited to 12 MiB and 32 million pixels. Independent hosts store pastes under `attachments/` in their private state directory. A subsequent paste removes files older than 24 hours. Programs may retain their own copies.

### Inline images

Pi can send [Kitty graphics commands](https://sw.kovidgoyal.net/kitty/graphics-protocol/) for direct, chunked PNGs, replay by ID and deletion. Reconnection restores static images positioned by row and column when present in the [pinned Ghostty snapshot format](https://github.com/ghostty-org/ghostty/blob/18a63623ef8699cfe2c98e1c001935613c9d362d/src/terminal/snapshot/snapshot.ksy). The browser never opens paths from terminal output to recover an image.

Each pane caches up to 24 images and 32 million pixels total. An additional index holds up to 8 MiB of Base64 text per pane to reuse identical PNGs when an application retransmits them during scrolling. This saves decoding work in the browser. The full data still travels over the connection. Live PNGs are limited to 12 MiB each. Animation, relative or virtual placement, complex cropping, multiple placements per image and complete image scrollback are unsupported.

## Scrollback and full-screen apps

Use **Settings → Preferences → Scrollback lines** to request 5,000 (default), 10,000 or 50,000 lines per pane in the browser. The exact number retained by Ghostty depends on how lines fit into memory pages. Larger buffers use more memory, especially with wide terminals and multiple splits. Lowering the limit can immediately discard older lines. Raising it cannot retrieve history the server no longer supplies.

- **Read earlier output** with the wheel or a vertical swipe. Incoming lines keep your place until older lines fall out of the buffer. Use the down arrow in the pane toolbar to jump to live output. Touch scrolling respects reduced motion and leaves mouse-aware applications in control when input is enabled.
- **Insert a line break** in a terminal chat with Shift+Enter or Ctrl+Enter. Portico pastes a newline when the program enables bracketed paste. Otherwise it sends the extended Shift+Enter sequence, which requires support from the program. Enter alone keeps its usual behavior.
- **Find text** in the active buffer with the search icon or **Find in terminal** in the pane menu. Ghostty shows the position and number of matches from top to bottom. Use Enter or F3 for the next match, Shift+Enter or Shift+F3 for the previous one, and Esc to close. On mobile, use the read-only strip or the touch key bar. Ctrl+F is reserved for the foreground program when the terminal has focus.
- **Search command history** from the desktop command palette or type `%` in Quick switch. Type part of a prompt or command and press Enter to scroll to it. This searches up to 64 prompt lines in the current Ghostty scrollback. A multiline prompt can put the command on a different line. The browser never reads shell history files or executes a result. For unmarked terminals or arbitrary output, use **Find in terminal**.
- **Jump between prompts** with ↑ or ↓ in an empty search field or choose **Previous prompt** or **Next prompt** from the command palette. Ghostty offers these controls in normal scrollback after receiving an OSC 133 prompt marker. They work read-only. The host does not inject shell hooks, and a reconnect can lose earlier markers.
- **Full-screen programs** such as Vim can use a separate, alternate screen. The application controls its own history. Browser search sees only the active buffer. Enable input to navigate inside the application. When reconnecting inside a full-screen app, Portico also restores the underlying shell history when available in the snapshot. For an inline Codex session, start `codex --no-alt-screen`.

## Terminal details and history

On desktop, **Details** follows the focused terminal and shows its host. Moving to a conversation or file clears the previous terminal's actions. Return to the terminal to copy its screen or adjust its size.

Choose **Terminal details** in the pane menu or command palette. The size row shows who controls the terminal. Use **Take control** to resize it to this pane or **Release control** to let another client manage it.

Locked terminals retain the program's size and allow scrolling. Desktop input enables automatic fitting by default. On mobile or with auto-fit off, choose **… → Fit to window** on the pane. If another client owns sizing, Portico keeps the existing dimensions and leaves the queue. Other clients can still type independently.

**Copy screen** uses the visible browser viewport. Clipboard access requires browser permission.

For a live terminal, **Copy history** and TXT use the active screen and up to 2,000 scrollback rows loaded in this pane (4 MiB limit). A new connection requests 1,000 recent rows. A full-screen program may offer only its current screen. The result tells you which portion was available. If output changes during a long copy, wait for a pause and try again. After exit you can still retrieve the output retained by the host.

When copying a long command after reconnecting, check the line breaks before running it. The current terminal runtime can turn a soft wrap into a newline on restore.

### Diagnose a slow connection

Open **Terminal details → Network diagnostics** for round-trip time, incoming and outgoing message bytes, queued sends, pending and peak rendering bytes, successful reconnects and the last recovery duration. Totals are uncompressed application bytes on this connection. Recovery statistics follow this terminal in the current pane. The panel refreshes every second while expanded and records no terminal text.

The latency indicator samples visible panes about every 12 seconds, including read-only panes. It measures a round trip through the gateway to the execution host, including scheduling. Program echo and drawing take additional time. A dash means no sample or a timeout. Hidden panes pause sampling. If the connection falls silent after typing, the pane checks more frequently and can start a reconnect in about 13 seconds. Check the last input before trying it again.

If a pane shows **Cannot start terminal** or **Cannot decode terminal**, choose **Retry** to reconnect that pane. It accepts no input while unavailable. Check the restored output before repeating a command. If startup keeps failing, copy any unsent drafts before reloading the page.

## Return to a hidden terminal

The browser loads other tabs on demand. It keeps up to three hidden panes on desktop, or four when leaving a four-pane tab. Narrow screens keep one. They stream read-only for up to 90 seconds. To save bandwidth, a hidden terminal may disconnect sooner after 128 KiB of full-screen redraws or 512 KiB of ordinary output. The program keeps running. Returning requests the latest screen and up to 1,000 recent rows, so older local history may disappear. Scrolling up, selecting text or leaving terminal search open exempts that pane from the traffic limit. The time and pane limits still apply. All visible splits share the page input switch.

If you return soon after a traffic or capacity eviction, **Syncing** may show the last known screen while the terminal reconnects. This preview is a still image of the text grid kept in this page for up to 90 seconds. It can omit image overlays. Wait for input access before typing. Keys pressed while reconnecting are never replayed.

## Track activity across hosts

**Overview** groups panes by host and puts blocked work first. Select a status to filter, then choose a pane or use **Next waiting pane**. **Awaiting reply** and **Next waiting pane** cycle through blocked panes, including snoozed ones. They skip reports, errors and failed checks. Session order in the sidebar stays as you arranged it.

![Activity by host with blocked work first and progress for running tasks](assets/activity.png)

Terminal programs can send [program status reports](https://www.superlogical.com/rex/docs/build/program-status) (OSC 7501). A single terminal can report work in progress, a child waiting for a decision and a failed check. The inbox counts that terminal once. Expand its task or open Overview to see the named entries. A new request or error wakes a snoozed terminal. Progress and the removal of individual entries leave the other known issues snoozed.

Answer a terminal's authorization, question or sign-in prompt in the original program. Its status text cannot grant permission. Only an ACP conversation can display an actionable agent permission request. Missing reports appear as unknown. A terminal bell briefly highlights its row.

The bell in Overview enables background notifications for this browser. Allow notifications when prompted. While the browser tab is hidden, newly blocked, completed and failed tasks can trigger generic alerts. Terminal notification events also produce a generic alert. No terminal text, host label, path or task title appears in the notification. Click the alert to locate the pane. Browser and operating system settings affect delivery.

Visible pages and hidden pages with notifications enabled share one status control connection per host. Updates are batched for about 180 ms. After 45 seconds without relevant events, the service checks a snapshot. Host configuration is checked about every 20 seconds. If the subscription fails, the browser uses HTTP while retrying. The last subscriber leaving closes the connection. These subscriptions cannot send terminal input.

Use [Inbox](tasks.md#handle-an-interruption) to review pending questions, errors and checks. You can [follow progress from a phone](guide.md#check-progress-and-reply-on-a-phone) without changing the desktop split.

## Preferences

Choose English or Simplified Chinese at sign-in or in **Settings → Language**. Each browser remembers its choice. Switching languages preserves drafts and connections. Names, paths, program messages and terminal output stay in their original language.

Portico uses Ghostty for all terminals. The browser loads its WebAssembly runtime on demand and draws text on Canvas. Your font determines row height. Changing the font or theme leaves the remote program running.

In **Settings → Preferences**, choose navigation on any edge, comfortable or compact spacing, font, size and colors. Top and bottom session bars scroll horizontally. The font preview includes keyboard symbols and Nerd Fonts icons. Every font choice uses the same bundled symbols, so no client installation is needed. The choice controls the text face. JetBrains Mono ships locally for Latin text. Other scripts and color emoji use system fonts. The icon set loads in the background when you open a terminal or the preview.
