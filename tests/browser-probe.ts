// Test-only entry. Load the real application first, then expose just the
// bindings used by browser scenarios. A getter follows reassignments on
// navigation, focus changes, sign-in and reconnect.
import "../frontend/app/main.ts";
import { tabLeaves } from "../frontend/workspace/layout.ts";
import { isAgent, isTerminal, paneKey, samePane, sameSession } from "../frontend/workspace/target.ts";
import { $ } from "../frontend/app/dom.ts";
import { agentStore } from "../frontend/app/agents-store.ts";
import { agents } from "../frontend/app/agents.ts";
import { recent, refresh } from "../frontend/app/session-list.ts";
import { notifyWorkChanged } from "../frontend/app/changes.ts";
import { mountTerminal } from "../frontend/app/engines.ts";
import { openFileAt, quoteFileToDraft, updateFileHosts } from "../frontend/app/files.ts";
import { gitStatus } from "../frontend/app/git-status.ts";
import { terminalImages } from "../frontend/app/images.ts";
import {
  fleet,
  hostColors,
  hostIcons,
  machine,
  machineRequest,
  syncFleet,
} from "../frontend/app/machines.ts";
import { allActivity, workInfo } from "../frontend/app/overview.ts";
import { resumeDraft, terminalInput } from "../frontend/app/page-input.ts";
import { referenceReader } from "../frontend/app/reference-reader.ts";
import { resources } from "../frontend/app/resources.ts";
import { changeSession, createSession, terminalDirectory } from "../frontend/app/sessions.ts";
import {
  currentWorkspace,
  layoutReady,
  moveTab,
  openNewTab,
  removeTab,
  renderTabs,
  saveLayout,
  selectedTab,
  terminalTabs,
  workspaceOf,
  workspaces,
} from "../frontend/app/tabs.ts";
import { taskStore } from "../frontend/app/task-store.ts";
import { ade } from "../frontend/app/tasks.ts";
import { terminalCache } from "../frontend/app/terminal-cache.ts";
import { detachedDrafts } from "../frontend/app/terminal.ts";
import { transfers } from "../frontend/app/transfers.ts";
import { openDirectoryView, openResource, openResources } from "../frontend/app/views.ts";
import {
  active,
  closePane,
  focusPane,
  focusPaneIndex,
  iconsLoading,
  iconsReady,
  page,
  panels,
  prefs,
  visitPane,
} from "../frontend/app/workspace.ts";
import { openPresetDialog, showWorkspaceList } from "../frontend/app/workspaces.ts";

const adeModel = { isAgent, isTerminal, paneKey, samePane, sameSession, tabLeaves };
const loadEditorProbe = (): Promise<typeof import("../editor.ts")> => import("/editor.bundle.js");

const probes = {
  adeModel: () => adeModel,
  activePane: () => () => active,
  current: () => active?.target,
  generation: () => active?.generation,
  socket: () => active?.socket,
  term: () => active?.term,
  loadEditorProbe: () => loadEditorProbe,
  $: () => $,
  active: () => active,
  ade: () => ade,
  agentStore: () => agentStore,
  agents: () => agents,
  allActivity: () => allActivity,
  changeSession: () => changeSession,
  closePane: () => closePane,
  createSession: () => createSession,
  currentWorkspace: () => currentWorkspace,
  detachedDrafts: () => detachedDrafts,
  fleet: () => fleet,
  focusPane: () => focusPane,
  focusPaneIndex: () => focusPaneIndex,
  gitStatus: () => gitStatus,
  hostColors: () => hostColors,
  hostIcons: () => hostIcons,
  iconsLoading: () => iconsLoading,
  iconsReady: () => iconsReady,
  layoutReady: () => layoutReady,
  machine: () => machine,
  machineRequest: () => machineRequest,
  mountTerminal: () => mountTerminal,
  moveTab: () => moveTab,
  notifyWorkChanged: () => notifyWorkChanged,
  openDirectoryView: () => openDirectoryView,
  openFileAt: () => openFileAt,
  openNewTab: () => openNewTab,
  openPresetDialog: () => openPresetDialog,
  openResource: () => openResource,
  openResources: () => openResources,
  page: () => page,
  panels: () => panels,
  prefs: () => prefs,
  quoteFileToDraft: () => quoteFileToDraft,
  recent: () => recent,
  referenceReader: () => referenceReader,
  refresh: () => refresh,
  removeTab: () => removeTab,
  renderTabs: () => renderTabs,
  resources: () => resources,
  resumeDraft: () => resumeDraft,
  saveLayout: () => saveLayout,
  selectedTab: () => selectedTab,
  showWorkspaceList: () => showWorkspaceList,
  syncFleet: () => syncFleet,
  taskStore: () => taskStore,
  terminalCache: () => terminalCache,
  terminalDirectory: () => terminalDirectory,
  terminalImages: () => terminalImages,
  terminalInput: () => terminalInput,
  terminalTabs: () => terminalTabs,
  transfers: () => transfers,
  updateFileHosts: () => updateFileHosts,
  visitPane: () => visitPane,
  workInfo: () => workInfo,
  workspaceOf: () => workspaceOf,
  workspaces: () => workspaces,
} satisfies Record<string, () => unknown>;

for (const [name, get] of Object.entries(probes)) {
  Object.defineProperty(window, name, { get });
}
