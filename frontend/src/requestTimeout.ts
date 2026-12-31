// Quick reads and small writes must not hang forever behind a stalled server. Uploads and AI calls take minutes, so
// they are left alone: only GET, PUT and DELETE without their own signal get a deadline.
export const QUICK_REQUEST_MS = 30_000
// Browser tests set this to a few hundred milliseconds instead of waiting 30 seconds.
const quickMs = () => Number((window as unknown as { __quickRequestMs?: number }).__quickRequestMs) || QUICK_REQUEST_MS

/** A signal that aborts after `ms`, also in browsers older than AbortSignal.timeout (Safari 16, Firefox 100). */
export function deadline(ms: number): AbortSignal {
  if (typeof AbortSignal.timeout === 'function') return AbortSignal.timeout(ms)
  const controller = new AbortController()
  window.setTimeout(() => controller.abort(new DOMException('The request timed out', 'TimeoutError')), ms)
  return controller.signal
}

export function withQuickTimeout(init?: RequestInit): RequestInit | undefined {
  const method = (init?.method ?? 'GET').toUpperCase()
  if (init?.signal || !['GET', 'PUT', 'DELETE'].includes(method)) return init
  return { ...init, signal: deadline(quickMs()) }
}

export async function fetchQuick(path: string, init?: RequestInit): Promise<Response> {
  try { return await fetch(path, withQuickTimeout(init)) } catch (error) { throw timeoutMessage(error) ?? error }
}

function timeoutMessage(error: unknown): Error | null {
  return error instanceof DOMException && error.name === 'TimeoutError'
    ? new Error('The server did not answer in time. Check that it is running and try again.')
    : null
}
