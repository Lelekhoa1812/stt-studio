import { useCallback, useEffect, useRef, useState } from 'react'
import { api, sendJson } from './api'
import type { SpeakerNames } from './transcriptExport'

const RETRY_MS = 15_000

export function cleanSpeakerNames(names: SpeakerNames): SpeakerNames {
  return Object.fromEntries(Object.entries(names).map(([label, name]) => [label, name.trim()]).filter(([, name]) => name))
}

/** Names given to speaker labels. They are stored on the job shortly after the last keystroke, so History shows them. */
export function useSpeakerNames(jobId: string | undefined, stored: SpeakerNames | undefined, onSaved: (jobId: string, names: SpeakerNames) => void) {
  const [names, setNames] = useState<SpeakerNames>({}), [unsaved, setUnsaved] = useState(false)
  const latest = useRef({ stored, onSaved })
  latest.current = { stored, onSaved }
  // Names typed but not saved yet, per job. A failed save stays here and is tried again, even after another job is opened.
  const waiting = useRef(new Map<string, SpeakerNames>())
  const retry = useRef<number>()
  const [saves, setSaves] = useState(0)  // re-checks the names on screen: one changed back during a save has to be sent too
  const shown = useRef(jobId)
  shown.current = jobId
  const flush = useCallback(async () => {
    window.clearTimeout(retry.current)
    const batch = [...waiting.current]
    await Promise.all(batch.map(async ([id, wanted]) => {
      try {
        await api(`/api/jobs/${encodeURIComponent(id)}/speaker-names`, { ...sendJson('PUT', { names: wanted }), keepalive: true })
        if (waiting.current.get(id) === wanted) waiting.current.delete(id)
        latest.current.onSaved(id, wanted)
        if (shown.current === id) { setUnsaved(false); setSaves(count => count + 1) }
      } catch (error) {
        if ((error as { status?: number }).status === 404) waiting.current.delete(id)
        if (shown.current === id) setUnsaved(true)
      }
    }))
    if (waiting.current.size) retry.current = window.setTimeout(() => void flush(), RETRY_MS)
  }, [])
  useEffect(() => {
    if (!jobId) return
    const wanted = cleanSpeakerNames(names), before = latest.current.stored ?? {}
    if (JSON.stringify(Object.entries(wanted).sort()) === JSON.stringify(Object.entries(before).sort())) { waiting.current.delete(jobId); return }
    waiting.current.set(jobId, wanted)
    const timer = window.setTimeout(() => void flush(), 700)
    return () => window.clearTimeout(timer)
  }, [names, jobId, saves, flush])
  useEffect(() => { const leave = () => void flush(); window.addEventListener('pagehide', leave); return () => window.removeEventListener('pagehide', leave) }, [flush])
  const load = (next: SpeakerNames = {}, id = '') => { const kept = waiting.current.get(id); void flush(); setNames(kept ?? next); setUnsaved(Boolean(kept)) }
  return { names, unsaved, load, flush, rename: (label: string, name: string) => setNames(current => ({ ...current, [label]: name })) }
}
