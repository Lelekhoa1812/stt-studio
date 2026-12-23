import { useEffect, useState } from 'react'
import { api } from './api'

export type KnownSpeakers = { enabled: boolean; limit: number; speakers: Array<{ id: string; name: string; created_at: number; samples: number }> }
export type JobVoices = { enabled: boolean; labels: string[] }

/** Said by whatever changes the saved voices, so other parts of the page read them again. */
export const VOICES_CHANGED = 'sttStudio:voices-changed'
export const voicesChanged = () => window.dispatchEvent(new Event(VOICES_CHANGED))

const NONE: JobVoices = { enabled: false, labels: [] }

/** Which speaker labels of a diarized job can be remembered. Empty until the engine answers, or when recognition is off. */
export function useJobVoices(jobId: string | undefined) {
  const [voices, setVoices] = useState<JobVoices>(NONE)
  useEffect(() => {
    setVoices(NONE)
    if (!jobId) return
    let stale = false
    const read = () => void api<Partial<JobVoices>>(`/api/jobs/${encodeURIComponent(jobId)}/voices`)
      .then(reply => { if (!stale) setVoices({ enabled: reply.enabled === true, labels: reply.labels ?? [] }) })
      .catch(() => { if (!stale) setVoices(NONE) })
    read()
    window.addEventListener(VOICES_CHANGED, read)
    return () => { stale = true; window.removeEventListener(VOICES_CHANGED, read) }
  }, [jobId])
  return voices
}
