// Test-only entry. Load the real application first, then expose just the
// bindings used by browser scenarios. A getter follows reassignments on
// navigation, focus changes, sign-in and reconnect.
import "../frontend/app/main.js";
import { tabLeaves } from "../frontend/workspace/layout.ts";
import { isAgent, isTerminal, paneKey, samePane, sameSession } from "../frontend/workspace/target.ts";
import { $ } from "../frontend/app/dom.js";
import { agentStore } from "../frontend/app/agents-store.js";
import { agents } from "../frontend/app/agents.js";
import { recent, refresh } from "../frontend/app/session-list.js";
import { notifyWorkChanged } from "../frontend/app/changes.js";
import { mountTerminal } from "../frontend/app/engines.js";
import { openFileAt, quoteFileToDraft, updateFileHosts } from "../frontend/app/files.js";
import { gitStatus } from "../frontend/app/git-status.js";
import { terminalImages } from "../frontend/app/images.js";
import {
  fleet,
  hostColors,
  hostIcons,
  machine,
  machineRequest,
  syncFleet,
} from "../frontend/app/machines.js";
import { allActivity, workInfo } from "../frontend/app/overview.js";
import { resumeDraft, terminalInput } from "../frontend/app/page-input.js";
import { referenceReader } from "../frontend/app/reference-reader.js";
import { resources } from "../frontend/app/resources.js";
import { changeSession, createSession, terminalDirectory } from "../frontend/app/sessions.js";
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
} from "../frontend/app/tabs.js";
import { taskStore } from "../frontend/app/task-store.js";
import { ade } from "../frontend/app/tasks.js";
import { terminalCache } from "../frontend/app/terminal-cache.js";
import { detachedDrafts } from "../frontend/app/terminal.js";
import { transfers } from "../frontend/app/transfers.js";
import { openDirectoryView, openResource, openResources } from "../frontend/app/views.js";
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
} from "../frontend/app/workspace.js";
import { openPresetDialog, showWorkspaceList } from "../frontend/app/workspaces.js";

const adeModel = { isAgent, isTerminal, paneKey, samePane, sameSession, tabLeaves };
const probes = {
  adeModel: () => adeModel,
  activePane: () => () => active,
  current: () => active?.target,
  generation: () => active?.generation,
  socket: () => active?.socket,
  term: () => active?.term,
  loadEditorProbe: () => () => import("/editor.bundle.js"),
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
};

for (const [name, get] of Object.entries(probes)) {
  Object.defineProperty(window, name, { get });
}
