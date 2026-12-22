import { fetchQuick } from '../requestTimeout'

// JSON request to the local engine. A failed response becomes an Error that carries the engine's own message and status.
export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetchQuick(path, options)
  if (!response.ok) throw await responseError(response)
  try { return await response.json() } catch (error) {
    if (options?.signal?.aborted) throw error
    throw new Error('The local service sent a reply that could not be read. Check that the backend is running, then try again.')
  }
}

export async function responseError(response: Response): Promise<Error & { status: number }> {
  let detail: unknown = ''
  try { const data = await response.json(); detail = data.detail || data.error || data.message || '' } catch { /* not JSON */ }
  return Object.assign(new Error(typeof detail === 'string' && detail ? detail : `Request failed (${response.status})`), { status: response.status })
}

export const sendJson = (method: string, body: unknown): RequestInit => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url; link.download = filename
  document.body.appendChild(link); link.click(); link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
