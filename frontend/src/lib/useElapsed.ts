import { useEffect, useState } from 'react'

/** Whole seconds since `active` became true. Resets when the wait ends. */
export function useElapsed(active: boolean) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    if (!active) { setSeconds(0); return }
    const started = Date.now()
    setSeconds(0)
    const id = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 250)
    return () => window.clearInterval(id)
  }, [active])
  return seconds
}
