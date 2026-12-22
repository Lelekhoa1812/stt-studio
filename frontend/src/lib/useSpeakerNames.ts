import { useCallback, useEffect, useRef, useState } from 'react'
import { api, sendJson } from './api'
import type { SpeakerNames } from './transcriptExport'

export function cleanSpeakerNames(names: SpeakerNames): SpeakerNames {
  return Object.fromEntries(Object.entries(names).map(([label, name]) => [label, name.trim()]).filter(([, name]) => name))
}

/** Names given to speaker labels. They are stored on the job shortly after the last keystroke, so History shows them. */
export function useSpeakerNames(jobId: string | undefined, stored: SpeakerNames | undefined, onSaved: (jobId: string, names: SpeakerNames) => void) {
  const [names, setNames] = useState<SpeakerNames>({}), [unsaved, setUnsaved] = useState(false)
  const latest = useRef({ stored, onSaved })
  latest.current = { stored, onSaved }
  // Names typed but not sent yet, with the job they belong to: opening another transcript sends them first.
  const waiting = useRef<{ jobId: string; names: SpeakerNames } | null>(null)
  const flush = useCallback(async () => {
    const next = waiting.current
    if (!next) return
    waiting.current = null
    try {
      await api(`/api/jobs/${encodeURIComponent(next.jobId)}/speaker-names`, { ...sendJson('PUT', { names: next.names }), keepalive: true })
      setUnsaved(false); latest.current.onSaved(next.jobId, next.names)
    } catch { setUnsaved(true) }
  }, [])
  useEffect(() => {
    if (!jobId) return
    const wanted = cleanSpeakerNames(names), before = latest.current.stored ?? {}
    const same = JSON.stringify(Object.entries(wanted).sort()) === JSON.stringify(Object.entries(before).sort())
    waiting.current = same ? null : { jobId, names: wanted }
    if (same) return
    const timer = window.setTimeout(() => void flush(), 700)
    return () => window.clearTimeout(timer)
  }, [names, jobId, flush])
  useEffect(() => { const leave = () => void flush(); window.addEventListener('pagehide', leave); return () => window.removeEventListener('pagehide', leave) }, [flush])
  const load = (next: SpeakerNames = {}) => { void flush(); setNames(next); setUnsaved(false) }
  return { names, unsaved, load, flush, rename: (label: string, name: string) => setNames(current => ({ ...current, [label]: name })) }
}
