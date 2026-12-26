export function reconnectDelay(attempt: number, random = Math.random()) {
  return Math.min(24_000, 1500 * 2 ** attempt) * (0.8 + random * 0.4);
}

// One retry belongs to one generation. Both triggers retire together on
// reset, switch or disposal. The callback can reconnect, never replay input.
export function scheduleReconnect(attempt: number, reconnect: () => void) {
  const timer = window.setTimeout(run, reconnectDelay(attempt));
  window.addEventListener("online", run);
  function cancel() {
    window.clearTimeout(timer);
    window.removeEventListener("online", run);
  }
  function run() {
    cancel();
    reconnect();
  }
  return cancel;
}
