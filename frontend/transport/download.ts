// Account for Blob URLs retained after handing a completed file to the browser.
export function fitsDownload(size: number, narrow: boolean, retained: number,
  jobs: readonly { file: Blob | null; done?: boolean; total?: number }[]) {
  const limit = (narrow ? 16 : 64) * 1024 * 1024;
  if (!Number.isSafeInteger(size) || size < 0 || size > limit) return false;
  for (const job of jobs) if (!job.done && !job.file) retained += job.total ?? 0;
  return retained + size <= limit * 2;
}
