# Browser startup and dependencies

[Architecture](../architecture.md) · [Protocol](../protocol.md) · [Testing](../testing.md)

The Go gateway embeds the browser application. A page starts from the entry document and loads one application module. Terminal and editor modules load on demand.

## Startup and module boundaries

The [page entry](../../frontend/app/main.ts) initializes the native DOM controllers synchronously after parsing and starts the session once all handlers are installed. Controllers import operations directly from the owner of each binding. Some controllers refer to each other through callbacks. Reading a peer's state during module evaluation would make those cycles sensitive to import order. Keep effects in initialization functions and move shared transitions into independent strict TypeScript modules.

The [strict project](../../tsconfig.json) checks state, transport, editor and Markdown modules. The [UI project](../../tsconfig.ui.json) checks DOM controllers with more permissive null and parameter inference. The [probe configuration](../../tests/tsconfig.json) extends it for `mise run check-ui`. A production build needs no probe source or Python environment. Keep new stateful logic in the strict project. ESLint checks browser globals and translations. esbuild links the same sources for production and the [disposable browser probe](../../tests/browser-probe.ts). Only the latter exposes internal bindings for integration tests.

| Owner | Local decisions | Browser integration |
| --- | --- | --- |
| Workspace | Identity, split trees, membership, local focus, revision conflicts | DOM focus, storage and workspace reads and writes |
| Keyboard | [Physical keys, platform defaults and binding conflicts](../../frontend/keyboard/bindings.ts) | [Focus and action dispatch](../../frontend/app/commands.ts), settings and local storage |
| Agents and tasks | Transcript deltas, receipt lookup, task versions, checkout ownership and check grouping | Polling, prompts, approvals and notifications |
| Files | Search ranking, host paths, reference validation and patch coordinates | File requests, editing and rendering |
| Terminal and transport | Probe timing, background budgets, revision feeds, retries, transfer admission and upload acknowledgements | Terminal engine, visibility, user input, progress and cancellation |

Host, pairing, task, check and session errors with user-facing details carry stable `portico.*` codes in the gateway response body. Keep HTTP status and credential headers independent of the wording. The [browser catalog](../../frontend/i18n/messages.ts) resolves known codes. Refresh existing tabs after updating the gateway to load new translations. The [contract check](../../tests/test_gateway_messages.py) compares the code sets, and TypeScript requires each code to reference a catalog entry. Static labels also use the catalog. ESLint checks literal translation calls and the HTML check covers template labels.

## Public asset transfers

Run `mise run web-build` after changing [the editor](../../editor.ts) or [Markdown rendering](../../markdown.ts). The [asset staging script](../../scripts/web-assets.ts) follows the entry bundle’s imports to include only the current `editor-chunk-*.js` files. Both file views import only the selected language and load Markdown rendering for Markdown files. They check cancellation after module loading and before creating a view. The extra requests trade latency on long links for [less initial transfer](../results.md#cold-text-editor--2026-12-26).

The build stages public files from the entry document and an explicit list of lazy imports and vendor dependencies. The executable embeds that snapshot. For live development, `mise run serve` checks for overrides of existing names in `static/` when the entry document is requested. Rebuild and restart for new filenames, vendor updates or changed editor chunks.

The [asset handler](../../server/internal/webassets/assets.go) groups styles inside explicit bundle comments. esbuild produces one application module so a high-latency connection avoids a request chain through the source graph. The gateway fingerprints that module and its lazy dependencies, including the editor, Ghostty runtime, WASM and fonts. Split another feature out when measurements show its cold transfer or evaluation cost outweighs the additional request on first use.

The entry document always requires revalidation. Other assets earn immutable caching only for an exact version match. Unversioned and mismatched URLs require revalidation. HTML, JavaScript, CSS and WASM can use gzip, with compressed bytes computed once per asset. For clients accepting Brotli, the build includes precompressed Ghostty JS and WASM. These stable files dominate startup requests and need no runtime substitutions. Recheck the binary size trade-off against [cold transfers](../results.md) after runtime upgrades. Skip compression for fonts and range requests. A user file from an authenticated route must never inherit the asset policy, even if it has a script or stylesheet extension.

## Interaction boundaries

Desktop browsers expose the full layout controls. Phones show one focused pane and use the session list to navigate the same layout. This keeps project organization and split ratios intact without requiring precise drags or small tab targets. Checking progress should leave the keyboard closed and the remote grid unchanged. The user can explicitly start a draft, open terminal keys or request a resize. Revisit phone layout editing if organizing terminals becomes a common touch workflow.

The desktop has one default [workspace shortcut](../guide.md#switch-sessions-and-run-commands). Quick switch takes focus before interpreting search prefixes. This avoids buffering a terminal keystroke while waiting for a second key or replaying it after a timeout. The button stays reachable even in focus mode. Additional bindings are local to the browser because keyboard layouts, applications and conflicts differ between clients sharing a workspace.

The operating system and browser can consume a key before the page sees it. For example, [Firefox](https://support.mozilla.org/en-US/kb/keyboard-shortcuts-perform-firefox-tasks-quickly) uses Ctrl+Shift+P for a private window and Ctrl+Shift+K for the Web Console on Windows. [Chrome](https://support.google.com/chrome/answer/157179?hl=en) uses Ctrl+Shift+M to switch profiles on Windows. Portico can check its own bindings for duplicates but cannot detect every outside reservation. Disabling workspace shortcuts in a terminal skips that dispatcher. Ghostty, clipboard handling, the page input switch and the connection still determine what reaches the PTY. Test delivery with a disposable PTY before adding another default.

CodeMirror normally binds Shift+Mod+K to deleting a line. That combination used to open Quick switch. Keep the editor's destructive binding disabled so an old navigation habit cannot remove text from a draft. Recheck the editor keymap when upgrading CodeMirror.

Idle input locking switches off terminal input locally on the inactive browser page. Other pages keep their own input state. The screen timeout is enforced by the service per login, including open streams. A browser reports elapsed time since trusted interaction in batches, without sending key or pointer data. Monitoring requests and terminal traffic never renew the login. A public login marker prevents delayed activity or lock requests from affecting a replacement cookie. The absolute eight-hour limit remains independent. The browser also checks deadlines on wake before processing input because background timers can be suspended. Use OS screen locking to protect the device itself, including browser memory and local drafts.

## Sources and dependencies

The [release builder](../../server/cmd/build/main.go) verifies the architecture-specific core archive against a pinned digest before embedding it in the Go executable. A user can transfer that executable without installing a language toolchain. Server releases and terminal runtime upgrades have separate lifetimes. Check live terminals and ACP activity before restarting either service.

The browser uses [coder/ghostty-web at d38d376](https://github.com/coder/ghostty-web/tree/d38d376527b766581c06144abb3a262e23bb1bf1) and the paired [libghostty-vt 1.1.0 build manifest](https://github.com/coder/ghostty-web/blob/d38d376527b766581c06144abb3a262e23bb1bf1/ghostty-build.json). The [initial experiment](../results.md#terminal-engine-comparison) used a different npm release. The pinned source exposes typed host events before they become input. Both assets are served locally with the project. Normal builds require no upstream downloads for the engine.

With curl and tar installed, run `mise run setup-ui` and then `mise run vendor-ghostty` from the repository root to rebuild. The [script](../../server/cmd/build/ghostty.go) verifies the source archive, bundles unmodified TypeScript with the project's esbuild and verifies [the WASM binary](../../static/ghostty.wasm) against the manifest. Its SHA-256 is `88a0576be140e0e2202b8308973f72dc4a218a0802f3223593fadcb816a2101b`. Keep the [browser module license](../../static/ghostty-web.LICENSE) and [Ghostty license](../../static/ghostty.LICENSE) together with the assets. Update the pair together and verify snapshot recovery, device replies, IME and multi-host isolation before adopting another revision.

## Terminal symbols

System fallback fonts can draw a single-cell character such as ⌘ over the next cell. The terminal uses two local subsets of [JetBrains Mono NL Nerd Font Mono 3.5.1](https://github.com/ryanoasis/nerd-fonts/releases/tag/v3.5.1) under the [SIL Open Font License](../../static/nerd.LICENSE). Both use a 600-unit advance per 1000 units. The ranges exclude Latin and CJK text so the selected text face and system CJK fallback still apply.

The small symbol face loads with the text fonts. The larger private-use face loads asynchronously after the first successful terminal mount or during settings preview. At 2 Mbit/s it can delay startup by over a second if downloaded alongside WASM. Begin the shared WASM fetch and Ghostty import at terminal dial while the text faces load. Wait for text metrics at mount to avoid fitting a fallback grid, leaving credentials, files and agent-only views independent of that download. Adding it to open and parked terminals once it loads forces a redraw with the new glyphs. Color emoji depend on the client operating system. Keep the two assets separate while loading the icons would delay terminal startup.

To regenerate the assets, verify the [release archive](https://github.com/ryanoasis/nerd-fonts/releases/download/v3.5.1/JetBrainsMono.tar.xz) against SHA-256 `04d5e8f903693f9dd13e16f867e994834e681eb3c72c0d337a770dcda09010cf`. Extract the font and OFL.txt in a temporary directory and run these commands with FontTools 4.69.1 and Brotli 1.2.1 installed. Copy both outputs into `static/` and OFL.txt to `static/nerd.LICENSE`. Run `mise run check appearance display` and inspect `⌘C ⌘⇧K ⌥Z` with adjacent icons in Ghostty after updates.

```sh
font=JetBrainsMonoNLNerdFontMono-Regular.ttf
pyftsubset "$font" --unicodes=U+2190-2BFF --flavor=woff2 --name-IDs='*' --no-recalc-timestamp --output-file=symbols.woff2
pyftsubset "$font" --unicodes=U+E000-F8FF,U+F0000-FFFFD --flavor=woff2 --name-IDs='*' --no-recalc-timestamp --output-file=nerd.woff2
```
