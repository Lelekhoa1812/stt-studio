import { useState } from 'react'
import { api } from '@/lib/api'
import { audioPath, jobRows, prettyError, type Job } from '@/lib/jobs'
import type { Project } from '@/lib/projects'
import { dropDraftsOf } from '@/lib/session'
import { normalizeSegments } from '@/lib/transcript'
import type { Documents } from '@/lib/useDocuments'
import type { useMessages } from '@/lib/useMessages'

type Context = {
  docs: Documents; messages: ReturnType<typeof useMessages>; projectList: Project[]; pauseWorkspace: () => void
  resetView: () => void
}

/** The History view and the saved jobs in it, plus reloading and restoring the transcript on screen. */
export function useHistory({ docs, messages: { setError, flash }, projectList, pauseWorkspace, resetView }: Context) {
  const { job, projectId, openedSavedAt, historyOpen, setHistoryOpen, viewed, setViewed, updateJob, drafts, setDrafts, forgetDraft, handedOver,
    workspace, workspaceNames, saved, savedNames, transcript, shownJob } = docs
  const [restoreConfirm, setRestoreConfirm] = useState(false), [audioConfirm, setAudioConfirm] = useState(false)

  const showView = (history: boolean) => {
    if (history === historyOpen) return
    pauseWorkspace(); void workspace.flush(); void workspaceNames.flush(); saved.load([]); savedNames.load()
    setHistoryOpen(history); setViewed(null); resetView()
  }
  const beforeRead = async () => { await Promise.all([saved.flush(), savedNames.flush(), workspace.flush(), workspaceNames.flush()]) }
  const openHistoryJob = (found: Record<string, unknown>) => {
    const next = { ...found, id: String(found.id ?? '') } as Job
    // Reopening the transcript on screen must not drop edits the engine has not taken, such as those in a conflict.
    if (saved.pendingEdits()?.jobId === next.id) return
    setViewed(next); resetView()
    const inWorkspace = workspace.pendingEdits()
    const mine = inWorkspace?.jobId === next.id ? inWorkspace : null, left = mine ? undefined : drafts.find(item => item.jobId === next.id), kept = mine ?? left
    if (kept) {
      saved.load(kept.baseline, { jobId: next.id, editedAt: kept.editedAt ?? null, unsaved: kept.segments, from: left })
      if (left) forgetDraft(left)
      flash('Your unsaved edits to this transcript are back. Undo removes them.', 7000)
    } else saved.load(normalizeSegments(next.segments), { jobId: next.id, editedAt: next.edited_at ?? null })
    // Only now: loading hands edits to the previous transcript back to the workspace, which needs its old value.
    handedOver.current = job?.id === next.id ? workspace.latest.current : null
    savedNames.load(next.speaker_names)
  }
  const forgetDeletedJob = (id: string) => {
    if (viewed?.id === id) { setViewed(null); saved.discard() }
    if (job?.id === id) {
      const project = projectId ? projectList.find(item => item.id === projectId) : undefined
      workspace.detach(project && { id: project.id, rows: normalizeSegments(project.segments), names: project.speakerNames, savedAt: openedSavedAt.current })
      updateJob(id, prev => ({ ...prev, has_audio: false }))
    }
    void dropDraftsOf(id); setDrafts(list => list.filter(item => item.jobId !== id))
  }
  // Another window saved this transcript first, and the person chose its version.
  const reloadTranscript = async () => {
    if (!shownJob?.id) return
    try {
      const found = await api<Job>(`/api/jobs/${encodeURIComponent(shownJob.id)}`); updateJob(found.id, prev => ({ ...prev, ...found }))
      const version = { jobId: found.id, editedAt: found.edited_at ?? null, settled: true }
      transcript.load(jobRows(found), version); if (historyOpen && job?.id === found.id) workspace.load(jobRows(found), version)
    } catch (e) { setError(prettyError(e)) }
  }
  const restoreOriginal = async () => {
    setRestoreConfirm(false)
    if (!shownJob?.id) return
    try {
      await transcript.flush()
      const found = await api<Job>(`/api/jobs/${encodeURIComponent(shownJob.id)}/restore`, { method: 'POST' })
      const rows = normalizeSegments(found.segments)
      updateJob(shownJob.id, prev => ({ ...prev, segments: rows, edited_at: null }))
      const version = { jobId: shownJob.id, editedAt: null, settled: true }
      transcript.load(rows, version); if (historyOpen && job?.id === shownJob.id) workspace.load(rows, version)
      flash('The original transcript is back.')
    } catch (e) { setError(prettyError(e)) }
  }
  const deleteAudio = async () => {
    setAudioConfirm(false); if (!viewed) return
    try {
      await api(audioPath(viewed.id), { method: 'DELETE' }); updateJob(viewed.id, prev => ({ ...prev, has_audio: false }))
      flash('Audio deleted. The transcript is still saved.')
    } catch (e) { setError(prettyError(e)) }
  }

  return {
    showView, beforeRead, openHistoryJob, forgetDeletedJob, reloadTranscript, restoreOriginal, deleteAudio,
    restoreConfirm, setRestoreConfirm, audioConfirm, setAudioConfirm,
  }
}
export type History = ReturnType<typeof useHistory>
