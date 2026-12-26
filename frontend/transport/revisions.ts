import { scheduleReconnect } from "./reconnect.ts";

// These streams carry monotonic revisions, never commands or document data.
// A reconnect gets the current revision and the owner decides whether to read.
export function revisionFeed(
  document: "tasks" | "workspaces",
  notify: (revision: number) => void,
  interrupted?: () => void,
) {
  let socket: WebSocket | undefined;
  let cancel: (() => void) | undefined;

  function connect(attempt: number) {
    const url = new URL("/api/sync/" + document + "/events", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = socket = new WebSocket(url);
    ws.onmessage = ({ data }) => {
      if (socket !== ws) return;
      const revision = Number(data);
      if (typeof data !== "string" || !/^(0|[1-9]\d*)$/.test(data) || !Number.isSafeInteger(revision)) {
        ws.close();
        return;
      }
      attempt = 0;
      notify(revision);
    };
    ws.onclose = () => {
      if (socket !== ws) return;
      cancel = scheduleReconnect(attempt, () => connect(attempt + 1));
      interrupted?.();
    };
  }

  return {
    get connected() { return socket?.readyState === WebSocket.OPEN; },
    start() {
      if (!socket) connect(0);
    },
    stop() {
      cancel?.();
      cancel = undefined;
      socket?.close();
      socket = undefined;
    },
  };
}
