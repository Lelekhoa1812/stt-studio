import { useEffect, useMemo, useRef, useState } from 'react'
import { api, sendJson } from '@/lib/api'
import { isActive, isDone, jobRows, prettyError, type Job } from '@/lib/jobs'
import type { ModelChoice } from '@/lib/modelChoice'
import { appendRunFields } from '@/lib/runFields'
import { readRunningJob, writeRunningJob } from '@/lib/session'
import { normalizeSegments } from '@/lib/transcript'
import type { Documents } from '@/lib/useDocuments'
import type { Engine } from '@/lib/useEngine'
import type { useMessages } from '@/lib/useMessages'
import type { RunOptions } from '@/lib/useRunSettings'
import type { RunState } from '@/lib/useRunState'
import type { SourceFile } from '@/lib/useSourceFile'

const LOST_JOB_MESSAGE = 'The local engine no longer has this job. It may have been deleted. Transcribe the file again.'

type Context = {
  docs: Documents; messages: ReturnType<typeof useMessages>; run: RunState; source: SourceFile; options: RunOptions; engine: Engine; choice: ModelChoice
}

/** Starting, following, cancelling and reconnecting to the workspace's transcription job. */
export function useRunControl({ docs, messages: { setError, setNotice, flash }, run, source, options, engine, choice }: Context) {
  const { job, setJob, jobRef, done, running, workspace, workspaceNames, segments, setProjectDirty, setDraftOnlyJob, hydratedJobId } = docs
  const { busy, setBusy, setModelLoading, pollingPaused, setPollingPaused, batchRunning, isProcessing } = run
  const { file, inputRef, locked, setUnsavedRecording } = source
  const { settings: { model, language }, setSettings, labelSpeakers, keepAudio } = options
  const { health, refresh } = engine
  const { selectedRuntime, caps, effectiveCompute, task } = choice
  const [runLanguage, setRunLanguage] = useState(''), [rerunLanguage, setRerunLanguage] = useState<string>()
  const [rerunConfirm, setRerunConfirm] = useState(false)

  const partialRows = useMemo(() => running ? normalizeSegments(job?.segments) : [], [running, job?.segments])
  const rawProgress = job?.progress ?? job?.percent ?? job?.progress_percent
  const parsedProgress = rawProgress == null ? null : Number(rawProgress)
  const progress = parsedProgress == null || !Number.isFinite(parsedProgress) ? null : Math.max(0, Math.min(100, parsedProgress))
  const statusLine = job?.cancel_requested ? 'Cancelling…' : job?.status === 'queued' ? 'Waiting in queue'
    : job?.diarize && progress === 100 ? 'Labelling speakers'
    : partialRows.length ? `${job?.task === 'translate' ? 'Translating' : 'Transcribing'}, ${partialRows.length} ${partialRows.length === 1 ? 'segment' : 'segments'} so far`
    : 'Transcribing audio'
  // Says that the transcript is ready, once, after a run watched on this page. Failures and cancellations show their own message.
  const watchedRun = useRef(false), [spokenEnd, setSpokenEnd] = useState('')
  useEffect(() => {
    if (running) watchedRun.current = true
    else if (watchedRun.current) { watchedRun.current = false; setSpokenEnd(job?.status === 'completed' ? 'The transcript is ready.' : '') }
  }, [running, job?.status])
  // For screen readers: one message per stage. The visible line counts segments, which would be read out every second.
  const spokenStatus = !running ? '' : job?.cancel_requested ? 'Cancelling the transcription.'
    : job?.status === 'queued' ? 'The transcription is waiting in the queue.'
    : job?.diarize && progress === 100 ? 'Speaker labelling is running.' : 'The transcription is running.'

  // The engine frees its job slot when a run ends, so the button must not wait for the next poll.
  const slotTaken = running || batchRunning, slotWasTaken = useRef(false)
  useEffect(() => { if (slotWasTaken.current && !slotTaken) void refresh(); slotWasTaken.current = slotTaken }, [slotTaken, refresh])
  // A page reload forgets the running job, but the engine does not. Its id is remembered, so the workspace reconnects to it.
  const resumeTried = useRef(false)
  useEffect(() => {
    const remembered = health === 'online' && !resumeTried.current ? readRunningJob() : null
    if (health === 'online') resumeTried.current = true
    if (!remembered) return
    api<Job>(`/api/jobs/${encodeURIComponent(remembered.id)}`).then(found => {
      if (jobRef.current || inputRef.current?.closest('.has-file')) return  // the person has already started something else
      setRunLanguage(remembered.language); workspaceNames.load(found.speaker_names)
      if (isActive(found.status)) { setBusy(true); setNotice('Reconnected to the transcription that was running.'); window.setTimeout(() => setNotice(''), 6000) }
      else {
        writeRunningJob(null)
        if (found.status === 'cancelled') {
          const kept = jobRows(found)
          flash(kept.length ? `Transcription cancelled. Kept ${kept.length} segment${kept.length === 1 ? '' : 's'} transcribed so far.`
            : 'Transcription cancelled before any speech was transcribed.', 6000)
        } else if (isDone(found.status)) flash('This transcription finished while the page was closed.', 6000)
      }
      if (isActive(found.status) || isDone(found.status)) setJob(found)
    }).catch(e => { if ((e as { status?: number }).status === 404) writeRunningJob(null) })
  }, [health])
  const showCancelled = (ended: Job) => {
    setBusy(false); writeRunningJob(null)
    const kept = normalizeSegments(ended.segments)
    workspace.load(kept, { jobId: ended.id, editedAt: ended.edited_at })
    flash(kept.length ? `Transcription cancelled. Kept ${kept.length} segment${kept.length === 1 ? '' : 's'} transcribed so far.`
      : 'Transcription cancelled before any speech was transcribed.', 6000)
  }
  useEffect(() => {
    if (!job?.id || !running || pollingPaused) return
    let cancelled = false
    let timer: number | undefined
    const poll = async () => {
      try {
        const next: any = await api(`/api/jobs/${encodeURIComponent(job.id)}`)
        if (cancelled) return
        const updated = { ...next, id: String(next.id ?? job.id) } as Job
        setJob(updated)
        if (updated.status === 'failed') { writeRunningJob(null); setBusy(false); setError(prettyError(new Error(String(updated.error || 'Transcription failed.')))) }
        if (updated.status === 'cancelled') showCancelled(updated)
        if (/^(queued|running)$/.test(updated.status)) timer = window.setTimeout(poll, 1000)
      } catch (e) {
        if (cancelled) return
        if ((e as { status?: number }).status === 404) {
          writeRunningJob(null); setBusy(false); setJob(prev => prev && { ...prev, status: 'failed', error: LOST_JOB_MESSAGE }); setError(LOST_JOB_MESSAGE)
          return
        }
        setBusy(false); setPollingPaused(true); setError(prettyError(e))
      }
    }
    void poll()
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [job?.id, running, pollingPaused])
  // Load the editable transcript once per job. AI results also replace `job`, and must never overwrite manual edits.
  useEffect(() => {
    if (!done || !job) return
    if (hydratedJobId.current === job.id) return
    writeRunningJob(null); setBusy(false)
    hydratedJobId.current = job.id
    // Names the engine gave recognised voices arrive with the finished job.
    if (job.speaker_names && Object.keys(job.speaker_names).length) workspaceNames.load(job.speaker_names)
    const rows = jobRows(job)
    if (rows.length || job.has_audio) setUnsavedRecording(null)  // no speech found means the recording is still all there is
    if (rows.length) workspace.load(rows, { jobId: job.id, editedAt: job.edited_at ?? null })
  }, [done, job])

  const loadModel = async () => {
    setModelLoading(true); setError('')
    try {
      await api('/api/models/load', sendJson('POST', { model, compute_type: effectiveCompute, runtime: selectedRuntime }))
      await refresh(); flash('Model is ready on this Mac.')
    } catch (e) { setError(prettyError(e)) } finally { setModelLoading(false) }
  }
  const performTranscribe = async (forcedLanguage?: string) => {
    if (!file) { inputRef.current?.click(); return }
    if (health === 'offline') { setError('The local transcription service is offline. Start the backend and try again.'); return }
    setBusy(true); setError(''); setNotice(''); if (!segments.length) setJob(null)
    const sentLanguage = caps.languageHint === 'auto' ? 'auto' : (forcedLanguage ?? language)
    const body = new FormData()
    body.append('file', file)
    appendRunFields(body, { settings: options.settings, choice, language: sentLanguage, labelSpeakers, markUnsure: options.markUnsure, batched: options.batched })
    if (keepAudio) body.append('keep_audio', 'true')
    try {
      const result: any = await api('/api/jobs', { method: 'POST', body })
      const id = String(result.id ?? result.job_id ?? result.job?.id ?? '')
      const normalized = { ...result, id, status: String(result.status ?? result.job?.status ?? 'queued'), task } as Job
      if (!normalized.id) throw new Error('The server started the job but did not return an ID.')
      hydratedJobId.current = null; workspace.load([]); workspaceNames.load(); setProjectDirty(true)
      writeRunningJob({ id: normalized.id, language: sentLanguage }); setPollingPaused(false); setRunLanguage(sentLanguage); setDraftOnlyJob(false)
      if (forcedLanguage !== undefined) setSettings(current => ({ ...current, language: forcedLanguage }))
      setJob(normalized)
    } catch (e) { setError(prettyError(e)); setBusy(false); void refresh() }  // the transcript on screen stays: no run replaced it
  }
  const cancelJob = async () => {
    if (!job?.id) return
    try {
      const next: any = await api(`/api/jobs/${encodeURIComponent(job.id)}/cancel`, { method: 'POST' })
      const updated = { ...job, ...next, id: String(next.id ?? job.id) } as Job
      setJob(updated); if (updated.status === 'cancelled') showCancelled(updated) /* it had not started, so it ends at once */
    } catch (e) { setError(prettyError(e)) }
  }
  const transcribe = (forcedLanguage?: string) => {
    if (locked) return
    if (!file) { inputRef.current?.click(); return }
    if (segments.length) { setRerunLanguage(forcedLanguage); setRerunConfirm(true); return }
    void performTranscribe(forcedLanguage)
  }
  const confirmRerun = () => { setRerunConfirm(false); void performTranscribe(rerunLanguage) }
  const retryPolling = () => { setError(''); setPollingPaused(false); setBusy(true) }
  // The run button and Cmd/Ctrl+Enter.
  const canRunByKey = !isProcessing || pollingPaused
  const runByKey = () => { if (pollingPaused) retryPolling(); else transcribe() }
  const pressRunButton = () => { if (pollingPaused) retryPolling(); else if (!busy && !engine.engineBusy) transcribe() }

  return {
    runLanguage, rerunConfirm, setRerunConfirm, confirmRerun, partialRows, progress, statusLine, spokenStatus, spokenEnd,
    loadModel, cancelJob, transcribe, canRunByKey, runByKey, pressRunButton,
  }
}
export type RunControl = ReturnType<typeof useRunControl>
