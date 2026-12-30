import { useEffect, useState } from 'react'

// The local API refuses requests without the token (401). Any caller, including ones that bypass api(), goes through
// window.fetch, so one wrapper notices the refusal and tells the app to ask for the token.
export const LOCKED_EVENT = 'stt:api-locked'

const OPEN_PATH = '/api/session'

export function isLockedReply(url: string, status: number, origin: string): boolean {
  if (status !== 401) return false
  const target = new URL(url, origin)
  if (target.origin !== origin || target.pathname === OPEN_PATH) return false
  return target.pathname.startsWith('/api/') || target.pathname.startsWith('/v1/')
}

export function watchForLockedEngine(): void {
  if ((window as unknown as { __sttAuthWatch?: boolean }).__sttAuthWatch) return
  ;(window as unknown as { __sttAuthWatch?: boolean }).__sttAuthWatch = true
  const original = window.fetch.bind(window)
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const response = await original(input, init)
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    if (isLockedReply(url, response.status, window.location.origin)) window.dispatchEvent(new Event(LOCKED_EVENT))
    return response
  }
}

// True when the engine has refused this browser: either a request was refused, or the status check says so.
// A network failure is not treated as locked, so the usual offline messages still appear. `unlock` is called once the token is accepted.
export function useApiLocked(): [locked: boolean, unlock: () => void] {
  const [locked, setLocked] = useState(false)
  useEffect(() => {
    const onLocked = () => setLocked(true)
    window.addEventListener(LOCKED_EVENT, onLocked)
    fetch(OPEN_PATH).then(response => response.ok ? response.json() : null)
      .then(data => { if (data && data.authorised === false) setLocked(true) })
      .catch(() => { /* offline: the app shows its own message */ })
    return () => window.removeEventListener(LOCKED_EVENT, onLocked)
  }, [])
  return [locked, () => setLocked(false)]
}
