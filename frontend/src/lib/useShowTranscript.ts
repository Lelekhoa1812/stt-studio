import { useEffect } from 'react'

/** Where the columns are stacked, the transcript is far below the control that fills it. Bring it into view when a run starts or a saved one opens. */
export function useShowTranscript(running: boolean, openedId?: string) {
  const show = () => {
    if (!window.matchMedia('(max-width: 960px)').matches) return
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    document.querySelector('.transcript-panel')?.scrollIntoView({ block: 'start', behavior: still ? 'auto' : 'smooth' })
  }
  useEffect(() => { if (running) show() }, [running])
  useEffect(() => { if (openedId) show() }, [openedId])
}
