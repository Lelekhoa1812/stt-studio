import { useEffect, useRef } from 'react'

/** Cancel and Discard remove the button that was pressed. The keyboard then goes on from the named one, not from the top of the page. */
export function useRefocus() {
  const refocus = useRef<{ from: Element; to: string } | null>(null)
  const thenFocus = (from: Element, to: string) => { refocus.current = { from, to } }
  useEffect(() => {
    const next = refocus.current, at = document.activeElement
    if (!next || at === next.from) return
    if (at && at !== document.body) { refocus.current = null; return }
    document.getElementById(next.to)?.focus({ preventScroll: true })
    if (document.activeElement?.id === next.to) refocus.current = null
  })
  return thenFocus
}
