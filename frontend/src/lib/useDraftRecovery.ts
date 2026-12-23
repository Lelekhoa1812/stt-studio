import { useEffect, useRef, useState } from 'react'
import { api } from '@/lib/api'
import { isActive, jobRows, type Job } from '@/lib/jobs'
import { readProjects, type Project } from '@/lib/projects'
import { abandonedDrafts, dropDraft, projectOf, stillOffered, watchDrafts, type Draft } from '@/lib/session'
import { sameTranscript } from '@/lib/transcript'
import type { Documents } from '@/lib/useDocuments'
import type { useMessages } from '@/lib/useMessages'
import type { SourceFile } from '@/lib/useSourceFile'

type Context = {
  docs: Documents; messages: ReturnType<typeof useMessages>; source: SourceFile; health: 'checking' | 'online' | 'offline'
  restoreProject: (project: Project, chosen?: Draft) => Promise<void>
}

/** Offering, restoring and discarding unsaved edits left behind earlier. */
export function useDraftRecovery({ docs, messages: { flash }, source, health, restoreProject }: Context) {
  const { job, setJob, jobRef, workspace, workspaceNames, setProjectDirty, setDraftOnlyJob, drafts, setDrafts, forgetDraft, offerDraft, hydratedJobId } = docs
  const { locked, workspaceAtRisk, clearWorkspace, setAwaitingAudio } = source
  const [draftConfirm, setDraftConfirm] = useState(false)
  // Offers edits left over from an earlier visit. A draft the engine already has (its save landed as the page closed) is dropped.
  // Checked again when this window gets the focus, for edits a window closed since then left behind.
  const offerLeftovers = useRef(() => {})
  const engineKnown = health !== 'checking', online = health === 'online'
  useEffect(() => {
    if (!engineKnown) return
    const offer = async () => {
      for (const draft of await abandonedDrafts(() => offerLeftovers.current())) {
        const found = online && !projectOf(draft.jobId) ? await api<Job>(`/api/jobs/${encodeURIComponent(draft.jobId)}`).catch(() => null) : null
        if (!stillOffered(draft)) continue  // settled while that was loading
        if (found && sameTranscript(jobRows(found), draft.segments)) { dropDraft(draft); forgetDraft(draft) }
        else offerDraft(draft)
      }
    }
    const again = () => void offer()
    offerLeftovers.current = again; again()
    window.addEventListener('focus', again)
    const unwatch = watchDrafts(() => {
      setDrafts(list => list.every(stillOffered) ? list : list.filter(stillOffered))
      void abandonedDrafts(() => offerLeftovers.current())  // offered here once that window closes
    })
    return () => { window.removeEventListener('focus', again); unwatch() }
  }, [engineKnown, online])
  const draft: Draft | undefined = drafts[0]
  const discardDraft = () => { if (draft) { dropDraft(draft); forgetDraft(draft) } }
  const restoreDraft = async () => {
    setDraftConfirm(false)
    if (!draft || locked) return
    const fromProject = projectOf(draft.jobId)
    if (fromProject) {
      const project = (await readProjects().catch(() => [])).find(item => item.id === fromProject)
      if (jobRef.current && isActive(jobRef.current.status)) return
      if (project) { await restoreProject(project, draft); return }
      clearWorkspace(); workspace.load(draft.baseline, { projectId: fromProject, from: draft }); workspaceNames.load(draft.names)
      forgetDraft(draft); setAwaitingAudio(true)
      flash('Restored the unsaved text. Its audio was not saved, so choose the file again to play it or save a project.', 7000); return
    }
    // The saved job brings its speaker names, file name and AI results. Without it only the text can be recovered.
    const found = await api<Job>(`/api/jobs/${encodeURIComponent(draft.jobId)}`).catch(() => null)
    if (jobRef.current && isActive(jobRef.current.status) || !stillOffered(draft)) return  // a run started, or another window took it, while this was loading
    // Audio in the workspace belongs to another file unless this draft is the transcript already on screen.
    // Asked about in a conflict; otherwise offered if they cannot be saved.
    if (jobRef.current?.id !== draft.jobId) clearWorkspace(); else workspace.load([], { settled: workspace.saveState === 'conflict' })
    // The job is loaded from the draft here, so the hydration in useRunControl must not overwrite the edits.
    hydratedJobId.current = draft.jobId
    setJob({ ...(found ?? { id: draft.jobId, status: 'completed' }), segments: draft.baseline })
    workspace.load(draft.baseline, { jobId: draft.jobId, editedAt: draft.editedAt ?? null, from: draft }); workspaceNames.load(found?.speaker_names)
    setProjectDirty(true); forgetDraft(draft); setDraftOnlyJob(!found); setAwaitingAudio(!found)
    flash('Restored unsaved edits.')
  }
  // Restoring replaces the workspace, so work that exists only there needs a yes first.
  const requestRestoreDraft = () => {
    if (locked) return
    const inConflict = workspace.saveState === 'conflict' && job?.id === draft?.jobId
    if (inConflict || workspaceAtRisk()) setDraftConfirm(true); else void restoreDraft()
  }
  return { draft, draftConfirm, setDraftConfirm, discardDraft, restoreDraft, requestRestoreDraft }
}
export type DraftRecovery = ReturnType<typeof useDraftRecovery>
