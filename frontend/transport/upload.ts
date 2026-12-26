// Go accepts a full 256 KiB frame except at EOF. Reduce outstanding frames
// when interactive traffic suffers, without changing the host protocol.
const chunk = 256 * 1024;

interface CopySource {
  host: string;
  path: string;
  size: number;
}

interface Job {
  source?: CopySource;
  host: string;
  path: string;
  file: Blob | null;
  done?: boolean;
  running?: boolean;
}

// A copy reserves a read on one link and a write on another.
function reservations(job: Job) {
  const endpoints = [{host: job.host, path: job.path, write: !!(job.file || job.source)}];
  if (job.source) endpoints.push({host: job.source.host, path: job.source.path, write: false});
  return endpoints;
}

function conflicts(job: Job, other: Job, constrained: (host: string) => boolean) {
  return reservations(job).some(a => reservations(other).some(b =>
    a.host === b.host && (constrained(a.host) || (a.path === b.path && (a.write || b.write)))));
}

export function nextTransfers<T extends Job>(jobs: T[], constrained: (host: string) => boolean): T[] {
  const running = jobs.filter(j => j.running && !j.done);
  const start: T[] = [];
  for (const job of jobs) {
    if (running.length >= 3) break;
    if (job.running || job.done) continue;
    if (running.some(other => conflicts(job, other, constrained))) continue;
    running.push(job);
    start.push(job);
  }
  return start;
}

export class UploadWindow {
  sent = 0;
  acknowledged: number | null = null;
  readonly size: number;

  constructor(size: number) {
    this.size = size;
  }

  acknowledge(offset: unknown) {
    const previous = this.acknowledged;
    const expected = previous === null ? 0 : Math.min(previous + chunk, this.size);
    if (offset !== expected || offset > this.sent || previous === this.size)
      throw Error("Unexpected upload acknowledgement");
    this.acknowledged = offset;
    return offset;
  }

  available(constrained: boolean) {
    if (this.acknowledged === null) return 0;
    const outstanding = this.sent - this.acknowledged;
    if (outstanding >= (constrained ? 1 : 4) * chunk) return 0;
    return Math.min(chunk, this.size - this.sent);
  }
}

type Upload = {
  host: string;
  path: string;
  signal: AbortSignal;
} & ({ file: Blob; source?: never } | { file: null; source: CopySource });

export function uploadFile(
  { host, path, signal, file, source }: Upload,
  constrained: (host: string) => boolean,
  progress: (offset: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const route = source ? "copy" : "write";
    const url = new URL("/api/" + host + "/files/" + route, location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(url);
    const size = (source ?? file).size;
    const state = new UploadWindow(size);
    // Copy data is sent by the gateway. Validate the same ACK sequence.
    if (source) state.sent = size;
    let reading = false;
    let committed = false;
    const abort = () => ws.close();
    signal.addEventListener("abort", abort, { once: true });
    ws.onclose = () => {
      signal.removeEventListener("abort", abort);
      reject(committed ? "unconfirmed" : "disconnected");
    };
    ws.onopen = () => {
      if (!signal.aborted)
        ws.send(JSON.stringify(source ? { source, path, size } : { action: "upload", path, size }));
    };

    // Acks can arrive while the slice is loading. Keep a single reader and
    // recheck capacity after the await before putting more data on the wire.
    async function fill() {
      if (reading || !file) return;
      reading = true;
      try {
        while (true) {
          const length = state.available(constrained(host));
          if (!length) return;
          const data = await file.slice(state.sent, state.sent + length).arrayBuffer();
          if (signal.aborted || ws.readyState !== WebSocket.OPEN) return;
          if (!state.available(constrained(host))) return;
          if (data.byteLength !== length) throw Error("Short file read");
          ws.send(data);
          state.sent += length;
        }
      } finally {
        reading = false;
      }
    }
    ws.onmessage = async ({ data }) => {
      if (signal.aborted) return;
      try {
        if (typeof data !== "string") throw Error();
        const reply: unknown = JSON.parse(data);
        if (!reply || typeof reply !== "object") throw Error();
        if ("error" in reply && typeof reply.error === "number") return reject(reply.error);
        if (committed && "done" in reply && reply.done === true) return resolve();
        if (!("received" in reply)) throw Error();
        const offset = state.acknowledge(reply.received);
        progress(offset);
        if (offset === size) {
          ws.send("commit");
          committed = true;
        } else {
          await fill();
        }
      } catch (error) {
        reject(committed ? "unconfirmed" : error);
      }
    };
  });
}
