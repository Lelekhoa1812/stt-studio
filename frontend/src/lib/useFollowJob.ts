import { useEffect, useRef, useState } from 'react'
import { api } from '@/lib/api'
import { isActive, jobRows, type Job } from '@/lib/jobs'
import type { Documents } from '@/lib/useDocuments'
import type { useMessages } from '@/lib/useMessages'

export type Followed = { id: string; status: string }

/** Follows an unfinished job opened or started in History until it ends. The workspace keeps following its own job. */
export function useFollowJob(docs: Documents, { flash, setError }: ReturnType<typeof useMessages>, onEnd: () => void) {
  const [id, setId] = useState(''), [followed, setFollowed] = useState<Followed>()
  const latest = useRef({ docs, flash, setError, onEnd })
  useEffect(() => { latest.current = { docs, flash, setError, onEnd } })
  const { historyOpen, viewed } = docs
  useEffect(() => { if (historyOpen && viewed && isActive(viewed.status)) setId(viewed.id) }, [historyOpen, viewed?.id, viewed?.status])
  useEffect(() => {
    if (!id) return
    let stopped = false, timer: number | undefined, lines = -1
    const poll = async () => {
      try {
        const next = await api<Job>(`/api/jobs/${encodeURIComponent(id)}`)
        if (stopped) return
        const { docs: current, flash, setError, onEnd } = latest.current
        const active = isActive(next.status), rows = jobRows(next)
        setFollowed({ id, status: next.status })
        if (current.viewed?.id === id) {
          current.setViewed(prev => prev && prev.id === id ? { ...prev, ...next, id } : prev)
          // Lines are read-only while the job runs, so replacing them cannot lose an edit.
          if (isActive(current.viewed.status) && (!active || rows.length !== lines)) {
            current.saved.load(rows, { jobId: id, editedAt: next.edited_at ?? null }); lines = rows.length
          }
        }
        if (!active && current.viewed?.id === id && next.speaker_names && Object.keys(next.speaker_names).length) current.savedNames.load(next.speaker_names)
        if (active) { timer = window.setTimeout(poll, 1000); return }
        setId(''); onEnd()
        if (next.status === 'completed') flash('The new transcription is ready in History.', 6000)
        else if (next.status === 'failed') setError(String(next.error || 'The transcription failed.'))
      } catch (error) {
        if (stopped) return
        if ((error as { status?: number }).status === 404) setId('')  // it was deleted
        else timer = window.setTimeout(poll, 3000)
      }
    }
    void poll()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [id])
  return { follow: setId, followed }
}
