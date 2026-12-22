import { useCallback, useEffect, useRef, useState } from 'react'
import { api, sendJson } from './api'
import type { SpeakerNames } from './transcriptExport'

const SAVE_DELAY_MS = 700
const RETRY_MS = 15_000

export function cleanSpeakerNames(names: SpeakerNames): SpeakerNames {
  return Object.fromEntries(Object.entries(names).map(([label, name]) => [label, name.trim()]).filter(([, name]) => name))
}

/** Names given to speaker labels, saved on the job shortly after the last keystroke.
 *  Only the names changed here are sent, so two windows naming different speakers keep each other's work. */
export function useSpeakerNames(jobId: string | undefined, onSaved: (jobId: string, names: SpeakerNames) => void) {
  const [base, setBase] = useState<SpeakerNames>({})  // as the engine has them, or all of them when there is no saved job
  // Changes not saved yet, per job. A failed save stays here and is tried again, even after another job is opened.
  const waiting = useRef(new Map<string, SpeakerNames>())
  const [changes, setChanges] = useState(0), [failed, setFailed] = useState<string>()
  const queue = useRef<Promise<void>>(Promise.resolve())
  const retry = useRef<number | undefined>(undefined)
  const shown = useRef(jobId), savedCallback = useRef(onSaved)
  shown.current = jobId; savedCallback.current = onSaved

  const send = useCallback(async (id: string, sent: SpeakerNames) => {
    try {
      const reply = await api<{ speaker_names: SpeakerNames }>(`/api/jobs/${encodeURIComponent(id)}/speaker-names`, { ...sendJson('PATCH', { names: sent }), keepalive: true })
      // A name typed again while this ran is still waiting.
      const left = Object.fromEntries(Object.entries(waiting.current.get(id) ?? {}).filter(([label, name]) => name !== sent[label]))
      if (Object.keys(left).length) waiting.current.set(id, left); else waiting.current.delete(id)
      // What was typed stays as typed (a trailing space, say); the engine's copy is trimmed.
      if (shown.current === id) { setBase({ ...reply.speaker_names, ...sent }); setFailed(undefined); setChanges(count => count + 1) }
      savedCallback.current(id, reply.speaker_names)
    } catch (error) {
      if ((error as { status?: number }).status === 404) waiting.current.delete(id)
      else setFailed(id)
    }
  }, [])
  // One save at a time, so an older name can never land after a newer one.
  const flush = useCallback(() => {
    window.clearTimeout(retry.current)
    queue.current = queue.current.then(async () => {
      for (const [id, sent] of [...waiting.current]) await send(id, sent)
      window.clearTimeout(retry.current)
      if (waiting.current.size) retry.current = window.setTimeout(() => void flush(), RETRY_MS)
    })
    return queue.current
  }, [send])

  useEffect(() => {
    if (!jobId || !waiting.current.has(jobId)) return
    const timer = window.setTimeout(() => void flush(), SAVE_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [changes, jobId, flush])
  // A closing page cannot wait its turn in the queue.
  useEffect(() => {
    const leave = () => waiting.current.forEach((sent, id) => void send(id, sent))
    window.addEventListener('pagehide', leave)
    return () => window.removeEventListener('pagehide', leave)
  }, [send])

  const load = (next: SpeakerNames = {}) => { void flush(); setBase(next) }
  const rename = (label: string, name: string) => {
    if (!jobId) { setBase(current => ({ ...current, [label]: name })); return }
    waiting.current.set(jobId, { ...waiting.current.get(jobId), [label]: name })
    setChanges(count => count + 1)
  }
  const names = jobId ? { ...base, ...waiting.current.get(jobId) } : base
  return { names, unsaved: Boolean(jobId) && failed === jobId && waiting.current.has(jobId!), load, flush, rename }
}
