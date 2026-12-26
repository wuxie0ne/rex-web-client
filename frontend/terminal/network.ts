// All panes share the path to the gateway, but a slow downstream host
// should not reduce the budget for unrelated machines.
const idleInterval = 12_000;
const interactiveInterval = 4_000;
const freshness = 2 * idleInterval;

export function createTerminalNetwork(clock = () => performance.now()) {
  const slowLinks = new Map<symbol, { host: string; until: number }>();

  function isConstrained(host: string) {
    if (!slowLinks.size) return false;
    const now = clock();
    for (const link of slowLinks.values()) {
      if (link.host === host && link.until > now) return true;
    }
    return false;
  }

  // One observer per socket generation. Stop on hide as well as disposal.
  function watch(host: string) {
    const token = Symbol();
    const uplink = Symbol();
    let queuedUntil = 0;
    let slow = 0;
    let expires = 0;
    let unanswered = 0;
    let next = 0;
    let interactive = false;
    function received() {
      unanswered = 0;
      interactive = false;
    }
    return {
      received,
      attached() {
        // Let the snapshot, resize and focus settle before measuring RTT.
        next = clock() + 600;
      },
      get dueIn() {
        return Math.max(0, next - clock());
      },
      stop() {
        received();
        slow = 0;
        slowLinks.delete(token);
        slowLinks.delete(uplink);
        queuedUntil = 0;
      },
      get slow() {
        const now = clock();
        return (slow === 2 && now < expires) || now < queuedUntil;
      },
      // Sample one second after editing. Avoid treating a transient send as
      // congestion. Output and pongs only attest to the opposite direction.
      buffered(bytes: number) {
        if (bytes) {
          queuedUntil = clock() + interactiveInterval;
          slowLinks.set(uplink, { host, until: queuedUntil });
          // Keep idle liveness checks but don't expedite a disconnect while
          // a paste is still draining ahead of any ping.
          if (interactive) received();
        } else {
          queuedUntil = 0;
          slowLinks.delete(uplink);
        }
      },
      pong(ms: number) {
        const now = clock();
        // Require two slow observations, with hysteresis for jitter.
        if (now >= expires || ms < 90) slow = 0;
        if (ms >= 120) slow = Math.min(2, slow + 1);
        expires = now + freshness;
        if (slow === 2) slowLinks.set(token, { host, until: expires });
        else slowLinks.delete(token);
      },
      get interactive() {
        return interactive;
      },
      // Null retires a silent socket. Timers after sleep may run before
      // queued socket events, so give a late wake-up fresh probes.
      sample(afterInput = false) {
        const now = clock();
        if (afterInput) interactive = true;
        if (afterInput || now > next + 6000) unanswered = 0;
        if (unanswered >= 3) return null;
        unanswered++;
        const delay = interactive ? interactiveInterval : idleInterval;
        next = now + delay;
        return delay;
      },
    };
  }

  // Each unprotected parked viewer has a cumulative budget per buffer.
  // Recheck pressure on each delta; a network change must not reset usage.
  function parkedBudget(host: string) {
    const bytes = { normal: 0, alternate: 0 };
    return (screen: keyof typeof bytes, length: number) => {
      bytes[screen] += length;
      const limit = screen === "alternate" ? 128 * 1024 : 512 * 1024;
      return bytes[screen] >= (isConstrained(host) ? limit / 4 : limit);
    };
  }

  return { watch, isConstrained, parkedBudget };
}

export const terminalNetwork = createTerminalNetwork();

// Application payload sizes after decompression. Do not retain messages,
// sockets, targets or a reference to the previous connection.
const encoder = new TextEncoder();
function payloadBytes(data: string | ArrayBuffer) {
  if (typeof data !== "string") return data.byteLength;
  return /[^\x00-\x7f]/.test(data) ? encoder.encode(data).length : data.length;
}

export class TerminalTraffic {
  received = 0;
  sent = 0;
  pending = 0;
  peak = 0;
  rtt: number | null = null;
  reconnects: number;
  lastRecovery: number | null;
  private interruptedAt: number | null;

  constructor(previous?: TerminalTraffic) {
    this.reconnects = previous?.reconnects ?? 0;
    this.lastRecovery = previous?.lastRecovery ?? null;
    this.interruptedAt = previous?.interruptedAt ?? null;
  }

  interrupted(now: number) {
    this.interruptedAt ??= now;
  }

  attached(now: number) {
    if (this.interruptedAt === null) return;
    this.reconnects++;
    this.lastRecovery = Math.round(now - this.interruptedAt);
    this.interruptedAt = null;
  }

  receive(data: string | ArrayBuffer) {
    this.received += payloadBytes(data);
  }

  send(socket: Pick<WebSocket, "send">, data: string | ArrayBuffer) {
    socket.send(data);
    this.sent += payloadBytes(data);
  }

  enqueue(length: number) {
    this.pending += length;
    this.peak = Math.max(this.peak, this.pending);
    return this.pending > 16 * 1024 * 1024;
  }
}
