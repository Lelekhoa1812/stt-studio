import { useRef, useState } from 'react'
import { isDone, type Job } from '@/lib/jobs'
import { sameDraft, type Draft } from '@/lib/session'
import { sameTranscript, type Segment } from '@/lib/transcript'
import { useSpeakerNames } from '@/lib/useSpeakerNames'
import { useTranscript } from '@/lib/useTranscript'

/** What is open: the workspace job and its project, the History job, both transcripts, and unsaved drafts. */
export function useDocuments() {
  const [job, setJob] = useState<Job | null>(null), [draftOnlyJob, setDraftOnlyJob] = useState(false)
  const jobRef = useRef(job)
  jobRef.current = job
  const hydratedJobId = useRef<string | null>(null)  // the job whose transcript the workspace has loaded
  const [projectId, setProjectId] = useState(''), [projectName, setProjectName] = useState(''), [projectDirty, setProjectDirty] = useState(false)
  const openedSavedAt = useRef<number | undefined>(undefined)  // when the open project was last saved, as this window knows it
  const [historyOpen, setHistoryOpen] = useState(false), [viewed, setViewed] = useState<Job | null>(null)

  // The workspace and History each hold their own transcript. The same job can be open in both, so a change made in one reaches the other.
  const updateJob = (id: string, change: (job: Job) => Job) => {
    setJob(prev => prev && prev.id === id ? change(prev) : prev); setViewed(prev => prev && prev.id === id ? change(prev) : prev)
  }
  // Edits from an earlier visit, or from a transcript that was left before its save failed.
  const [drafts, setDrafts] = useState<Draft[]>([])
  // A saved version settles only a draft with the same text. A different one is still the person's to restore or discard.
  const settleDraft = (id: string, rows: Segment[]) => setDrafts(list => list.filter(draft => draft.jobId !== id || !sameTranscript(draft.segments, rows)))
  const forgetDraft = (known: Draft) => setDrafts(list => list.filter(draft => !sameDraft(draft, known)))
  const offerDraft = (draft: Draft) => setDrafts(list => [draft, ...list.filter(other => !sameDraft(other, draft))])
  const storeNames = (id: string, names: Record<string, string>) => updateJob(id, prev => ({ ...prev, speaker_names: names }))
  const workspaceNames = useSpeakerNames(job?.id, (id, names) => storeNames(id, names), true)
  const workspace = useTranscript('workspace', (id, rows, editedAt) => {
    settleDraft(id, rows); if (rows === handedOver.current) saved.continueFrom(id, rows, editedAt)
    setDraftOnlyJob(false); updateJob(id, prev => ({ ...prev, edited_at: editedAt, segments: rows }))
  }, offerDraft, workspaceNames.names)
  // The workspace lines as they were when History opened the same transcript with them.
  const handedOver = useRef<Segment[] | null>(null)
  // History continues from the workspace's unsaved edits, so its later version goes back there instead of competing with it.
  const returnEdits = (draft: Draft) => {
    if (job?.id === draft.jobId && workspace.latest.current === handedOver.current) {
      workspace.load(draft.baseline, { jobId: draft.jobId, editedAt: draft.editedAt ?? null, from: draft, settled: true })
    } else offerDraft(draft)
  }
  const saved = useTranscript('history', (id, rows, editedAt) => {
    settleDraft(id, rows); updateJob(id, prev => ({ ...prev, edited_at: editedAt, segments: rows }))
    if (job?.id === id) workspace.load(rows, { jobId: id, editedAt, settled: !workspace.pendingEdits() || workspace.latest.current === handedOver.current })
  }, returnEdits)
  const savedNames = useSpeakerNames(viewed?.id, (id, names) => { storeNames(id, names); if (job?.id === id) workspaceNames.load(names) })

  const done = Boolean(job && isDone(job.status))
  const running = Boolean(job && !done && !/failed|error|cancel/i.test(job.status))
  // History only swaps what the transcript panel shows; the workspace state stays untouched behind it.
  const transcript = historyOpen ? saved : workspace, naming = historyOpen ? savedNames : workspaceNames, shownJob = historyOpen ? viewed : job

  return {
    job, setJob, jobRef, hydratedJobId, draftOnlyJob, setDraftOnlyJob, projectId, setProjectId, projectName, setProjectName, projectDirty, setProjectDirty, openedSavedAt,
    historyOpen, setHistoryOpen, viewed, setViewed, updateJob, drafts, setDrafts, forgetDraft, offerDraft, handedOver,
    workspace, workspaceNames, saved, savedNames, done, running, transcript, naming, shownJob,
    segments: workspace.rows, speakerNames: workspaceNames.names, panelSegments: transcript.rows, panelNames: naming.names,
  }
}
export type Documents = ReturnType<typeof useDocuments>
