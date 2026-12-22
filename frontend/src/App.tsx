import { type ChangeEvent, type DragEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AiMode, AiModes, AiResult, AiSupport } from '@/components/AiModes'
import { AudioPlayer } from '@/components/AudioPlayer'
import { BatchPanel } from '@/components/BatchPanel'
import { ConfigPanel, type RunSettings } from '@/components/ConfigPanel'
import { ExportMenu } from '@/components/ExportMenu'
import { HistoryPanel } from '@/components/HistoryPanel'
import { Modal } from '@/components/Modal'
import { ModelStorage } from '@/components/ModelStorage'
import { Recorder } from '@/components/Recorder'
import { SpeakerTag } from '@/components/SegmentList'
import { type SpeakerSupport, UNKNOWN_SPEAKER_SUPPORT } from '@/components/SpeakerLabelOption'
import { TranscriptEditor } from '@/components/TranscriptEditor'
import { Waveform } from '@/components/Waveform'
import { api, saveBlob, sendJson } from '@/lib/api'
import { ignoredControlsMessage } from '@/lib/ignoredControls'
import { languageName } from '@/lib/languages'
import { fileAcceptAttribute, isAcceptedMediaFile, type MediaCaps } from '@/lib/mediaAccept'
import { capabilitiesOf, customModel, modelList, presets, REPOSITORY_ID, type Model } from '@/lib/models'
import { MAX_SPEAKER_NAME, PROJECT_FILE_EXTENSION, ProjectFileError, decodeProjectFile, encodeProjectFile, projectFileName } from '@/lib/projectFile'
import { readProjects, removeProject, writeProject, type Project } from '@/lib/projects'
import { abandonedDrafts, dropDraft, dropDraftsOf, projectKey, projectOf, sameDraft, readRunningJob, savedDefaultLanguage, saveDefaultLanguage, stillOffered, watchDrafts, writeRunningJob, type Draft, savedModel, saveModel } from '@/lib/session'
import { normalizeSegments, sameTranscript, timecode, type Segment } from '@/lib/transcript'
import { transcriptDigest } from '@/lib/transcriptDigest'
import { speakerDisplayName, toTxt } from '@/lib/transcriptExport'
import { usePlayer } from '@/lib/usePlayer'
import { cleanSpeakerNames, useSpeakerNames } from '@/lib/useSpeakerNames'
import { useTranscript, type SaveState } from '@/lib/useTranscript'
import { Activity, AudioLines, Check, Copy, Download, FileAudio2, FolderOpen, HardDrive, History, LoaderCircle, Mic2, Save, ShieldCheck, Trash2, Upload, X } from 'lucide-react'

type Job = { id: string; status: string; progress?: number; segments?: unknown[]; error?: string; ai_results?: AiResult[]; speaker_names?: Record<string, string>; edited_at?: number | null; has_audio?: boolean; filename?: string | null; [key: string]: unknown }
type EngineLimits = { beam_size?: [number, number]; max_batch_files?: number; max_active_jobs?: number }

const baseLanguage = (code: string) => code.toLowerCase().split(/[-_]/)[0]
const cx = (...xs: Array<string | false | undefined | null>) => xs.filter(Boolean).join(' ')
function fmtBytes(n: number) { if (n < 1024 ** 2) return `${Math.round(n / 1024)} KB`; return `${(n / 1024 ** 2).toFixed(1)} MB` }
const isDone = (status?: string) => /completed|complete|done|succeeded|success/i.test(status ?? '')
const isActive = (status?: string) => /^(queued|running)$/.test(status ?? '')
const jobRows = (job: Job) => normalizeSegments(job.segments ?? (job.result as any)?.segments ?? (job.transcription as any)?.segments)
const audioPath = (id: string) => `/api/jobs/${encodeURIComponent(id)}/audio`

const LOST_JOB_MESSAGE = 'The local engine no longer has this job. It may have been deleted. Transcribe the file again.'
function prettyError(error: unknown) {
  const message = error instanceof Error ? error.message : 'Something went wrong.'
  if (/failed to fetch|networkerror/i.test(message)) return 'Can’t reach the local transcription service. Check that the STT backend is running, then retry.'
  if (/ffmpeg/i.test(message)) return 'Audio decoder unavailable. Install ffmpeg and restart the local service.'
  return message
}

const SAVE_TEXT: Record<SaveState, string> = {
  clean: 'Saved to History on this Mac', saved: 'Edits saved to History on this Mac', pending: 'Saving edits…', saving: 'Saving edits…',
  failed: 'Unsaved edits · Session only until you save', conflict: 'Unsaved edits · Changed in another window', gone: 'Session only · No longer in History',
}

export default function App() {
  const inputRef = useRef<HTMLInputElement>(null), importRef = useRef<HTMLInputElement>(null)
  const [startModel] = useState(savedModel)  // the choice from the last visit
  const [health, setHealth] = useState<'checking'|'online'|'offline'>('checking'), [models, setModels] = useState<Model[]>(() => [...presets.map(m=>({...m})), ...(!startModel || presets.some(m=>m.id===startModel.id) ? [] : [startModel.custom ? customModel(startModel.id) : { id: startModel.id, name: startModel.id }])]), [modelsError, setModelsError] = useState(''), [computeTypes, setComputeTypes] = useState(['int8','float16','float32']), [loadedModels, setLoadedModels] = useState<Array<{model:string;compute_type:string;runtime?:string}>>([])
  // The engine does not list custom repositories, so they are kept here and merged back into every refresh.
  const customModelsRef = useRef<Model[]>(startModel?.custom ? [customModel(startModel.id)] : [])
  const [mediaCaps, setMediaCaps] = useState<MediaCaps | null>(null), [engineLimits, setEngineLimits] = useState<EngineLimits | null>(null), [languages, setLanguages] = useState<string[]>(), [activeJobs, setActiveJobs] = useState<number | null>(null), [draftOnlyJob, setDraftOnlyJob] = useState(false)
  const [speakerSupport, setSpeakerSupport] = useState<SpeakerSupport>(UNKNOWN_SPEAKER_SUPPORT), [labelSpeakers, setLabelSpeakers] = useState(false), [translate, setTranslate] = useState(false), [keepAudio, setKeepAudio] = useState(false)
  const [file, setFile] = useState<File | null>(null), [dragging, setDragging] = useState(false), [recording, setRecording] = useState(false)
  const [settings, setSettings] = useState<RunSettings>(() => ({ model: startModel?.id ?? 'small', compute: 'int8', language: savedDefaultLanguage(), beam: 5, vad: true, prompt: '' }))
  const { model, compute, language, beam, vad, prompt } = settings
  const [defaultLanguage, setDefaultLanguage] = useState(savedDefaultLanguage), [languageSaved, setLanguageSaved] = useState(false), [runLanguage, setRunLanguage] = useState(''), [rerunLanguage, setRerunLanguage] = useState<string>()
  const [job, setJob] = useState<Job | null>(null), [busy, setBusy] = useState(false), [modelLoading, setModelLoading] = useState(false), [pollingPaused, setPollingPaused] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('')
  const [audioUrl, setAudioUrl] = useState(''), [query, setQuery] = useState('')
  const [projectId, setProjectId] = useState(''), [projectName, setProjectName] = useState(''), [projectDirty, setProjectDirty] = useState(false), [projectList, setProjectList] = useState<Project[]>([])
  const [saveOpen, setSaveOpen] = useState(false), [libraryOpen, setLibraryOpen] = useState(false), [projectListLoading, setProjectListLoading] = useState(false), [projectNameInput, setProjectNameInput] = useState(''), [pendingOpen, setPendingOpen] = useState<Project | null>(null), [deleteTarget, setDeleteTarget] = useState<Project | null>(null), [projectError, setProjectError] = useState('')
  const [heldRecording, setHeldRecording] = useState<File | null>(null)
  // The recording now in the workspace, until it is transcribed or saved. Like a held one, it exists nowhere else.
  const [unsavedRecording, setUnsavedRecording] = useState<File | null>(null)
  const recordings = useRef(new WeakSet<File>())
  const [draftConfirm, setDraftConfirm] = useState(false), [awaitingAudio, setAwaitingAudio] = useState(false), [saveClash, setSaveClash] = useState(false)
  const openedSavedAt = useRef<number | undefined>(undefined)  // when the open project was last saved, as this window knows it
  const [pendingFile, setPendingFile] = useState<File | null>(null), [removeConfirm, setRemoveConfirm] = useState(false), [rerunConfirm, setRerunConfirm] = useState(false), [restoreConfirm, setRestoreConfirm] = useState(false), [audioConfirm, setAudioConfirm] = useState(false), [savingProject, setSavingProject] = useState(false)
  const savingRef = useRef(false)
  // Keyboard navigation: the segment moved to with the arrow keys, and the transcript search box for Cmd/Ctrl+F.
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  useEffect(() => { if (activeSegmentId) document.querySelector(`[data-segment-id="${CSS.escape(activeSegmentId)}"]`)?.scrollIntoView({ block: 'nearest' }) }, [activeSegmentId])
  // Reported by the batch queue, so a single-file run cannot start while a batch is still going.
  const [batchRunning, setBatchRunning] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false), [viewed, setViewed] = useState<Job | null>(null)
  const [aiSupport, setAiSupport] = useState<AiSupport>({ checked: false, available: false, reason: null }), [aiMode, setAiMode] = useState<AiMode>('off'), [aiBusy, setAiBusy] = useState<string[]>([]), [aiError, setAiError] = useState<{ key: string; message: string } | null>(null)
  // One AbortController per running AI request, keyed like aiBusy, so Cancel can abort the fetch.
  const aiControllers = useRef(new Map<string, AbortController>())
  // The transcript each AI result was written from, this session only. A result loaded from History has no entry; its saved digest is used.
  const aiSourceRef = useRef(new Map<string, string>())
  const noticeTimer = useRef<number | undefined>(undefined)
  useEffect(() => { if (error) setNotice('') }, [error])  // an old success message beside a new error reads as if both were true
  const flash = (message: string, ms = 4000) => { window.clearTimeout(noticeTimer.current); setNotice(message); noticeTimer.current = window.setTimeout(() => setNotice(''), ms) }

  // The workspace and History each hold their own transcript. The same job can be open in both, so a change made in one reaches the other.
  const updateJob = (id: string, change: (job: Job) => Job) => { setJob(prev => prev && prev.id === id ? change(prev) : prev); setViewed(prev => prev && prev.id === id ? change(prev) : prev) }
  // Edits from an earlier visit, or from a transcript that was left before its save failed.
  const [drafts, setDrafts] = useState<Draft[]>([])
  // A saved version settles only a draft with the same text. A different one is still the person's to restore or discard.
  const settleDraft = (id: string, rows: Segment[]) => setDrafts(list => list.filter(draft => draft.jobId !== id || !sameTranscript(draft.segments, rows)))
  const forgetDraft = (known: Draft) => setDrafts(list => list.filter(draft => !sameDraft(draft, known)))
  const offerDraft = (draft: Draft) => setDrafts(list => [draft, ...list.filter(other => !sameDraft(other, draft))])
  const storeNames = (id: string, names: Record<string, string>) => updateJob(id, prev => ({ ...prev, speaker_names: names }))
  const workspaceNames = useSpeakerNames(job?.id, (id, names) => storeNames(id, names), true)
  const workspace = useTranscript('workspace', (id, rows, editedAt) => { settleDraft(id, rows); if (rows === handedOver.current) saved.continueFrom(id, rows, editedAt); setDraftOnlyJob(false); updateJob(id, prev => ({ ...prev, edited_at: editedAt, segments: rows })) }, offerDraft, workspaceNames.names)
  // The workspace lines as they were when History opened the same transcript with them.
  const handedOver = useRef<Segment[] | null>(null)
  // History continues from the workspace's unsaved edits, so its later version goes back there instead of competing with it.
  const returnEdits = (draft: Draft) => {
    if (job?.id === draft.jobId && workspace.latest.current === handedOver.current) workspace.load(draft.baseline, { jobId: draft.jobId, editedAt: draft.editedAt ?? null, from: draft, settled: true })
    else offerDraft(draft)
  }
  const saved = useTranscript('history', (id, rows, editedAt) => { settleDraft(id, rows); updateJob(id, prev => ({ ...prev, edited_at: editedAt, segments: rows })); if (job?.id === id) workspace.load(rows, { jobId: id, editedAt, settled: !workspace.pendingEdits() || workspace.latest.current === handedOver.current }) }, returnEdits)
  const savedNames = useSpeakerNames(viewed?.id, (id, names) => { storeNames(id, names); if (job?.id === id) workspaceNames.load(names) })
  const segments = workspace.rows, speakerNames = workspaceNames.names

  const done = Boolean(job && isDone(job.status))
  const running = Boolean(job && !done && !/failed|error|cancel/i.test(job.status))
  const viewedName = viewed?.filename || ''
  const viewedStatus = String(viewed?.status ?? '')
  const viewedEditable = /^(completed|cancelled)$/.test(viewedStatus)
  // History only swaps what the transcript panel shows; the workspace state stays untouched behind it.
  const transcript = historyOpen ? saved : workspace, naming = historyOpen ? savedNames : workspaceNames, shownJob = historyOpen ? viewed : job
  const panelSegments = transcript.rows, panelNames = naming.names
  const workspaceFilename = file?.name ?? job?.filename ?? undefined
  const panelFilename = historyOpen ? viewedName : workspaceFilename
  const panelRunning = !historyOpen && running
  const partialRows = useMemo(() => running ? normalizeSegments(job?.segments) : [], [running, job?.segments])
  useEffect(() => { setAiMode('off'); setAiError(null) }, [shownJob?.id])
  // Audio for the workspace is the chosen file. After a reload it can only come from the copy kept with the job.
  const workspacePlayer = usePlayer(audioUrl || (done && job?.has_audio ? audioPath(job.id) : ''))
  const savedPlayer = usePlayer(historyOpen && viewed?.has_audio ? audioPath(viewed.id) : '')
  const player = historyOpen ? savedPlayer : workspacePlayer
  const diarizationReport = (shownJob?.info as { diarization?: { status?: string; reason?: string } } | null | undefined)?.diarization
  const damage = (shownJob?.info as { audio_damaged?: unknown } | null | undefined)?.audio_damaged, audioDamaged = typeof damage === 'string' ? damage : ''
  const partialLabels = [...new Set(partialRows.flatMap(s => s.speaker ? [s.speaker] : []))]
  const isProcessing = busy || running || modelLoading || batchRunning
  const locked = isProcessing || recording
  const beamMax = engineLimits?.beam_size?.[1] ?? 20
  const maxBatchFiles = engineLimits?.max_batch_files ?? 25
  const engineBusy = activeJobs !== null && engineLimits?.max_active_jobs !== undefined && activeJobs >= engineLimits.max_active_jobs
  const effectiveAiSupport: AiSupport = !historyOpen && workspace.saveState === 'gone' ? { checked: true, available: false, reason: 'This transcript is no longer in History, so AI modes cannot run on it.' } : draftOnlyJob && !historyOpen ? { checked: true, available: false, reason: 'AI runs on a saved job. Open it from History.' } : aiSupport
  const selectedModel = models.find(item => item.id === model)
  const selectedRuntime = selectedModel?.runtime || 'faster-whisper'
  const caps = capabilitiesOf(selectedModel)
  // Speaker labels match segment times, so an untimed runtime (MLX) cannot offer them.
  const timedSegments = caps.timedSegments ?? selectedRuntime !== 'mlx-audio'
  const effectiveSpeakerSupport: SpeakerSupport = timedSegments ? speakerSupport : { checked: true, available: false, reason: 'Speaker labels need timed segments. The MLX runtime returns one untimed segment, so choose a faster-whisper model.' }
  const effectiveCompute = caps.computeTypes ? compute : 'native'
  const task = translate && caps.translation ? 'translate' : 'transcribe'
  const modelIsLoaded = loadedModels.some(item=>item.model===model&&item.compute_type===effectiveCompute&&(item.runtime || 'faster-whisper')===selectedRuntime)
  const rawProgress = job?.progress ?? job?.percent ?? job?.progress_percent
  const parsedProgress = rawProgress == null ? null : Number(rawProgress)
  const progress = parsedProgress == null || !Number.isFinite(parsedProgress) ? null : Math.max(0, Math.min(100, parsedProgress))
  const detectedLanguage = (job?.info as { language?: unknown } | null | undefined)?.language
  const detectedCode = typeof detectedLanguage === 'string' ? detectedLanguage : ''
  const languageMismatch = !historyOpen && done && runLanguage === 'auto' && job?.task !== 'translate' && caps.languageHint !== 'auto' && defaultLanguage !== 'auto' && Boolean(detectedCode) && baseLanguage(detectedCode) !== baseLanguage(defaultLanguage)
  const statusLine = job?.cancel_requested ? 'Cancelling…' : job?.status === 'queued' ? 'Waiting in queue' : job?.diarize && progress === 100 ? 'Labelling speakers' : partialRows.length ? `${job?.task === 'translate' ? 'Translating' : 'Transcribing'}, ${partialRows.length} ${partialRows.length === 1 ? 'segment' : 'segments'} so far` : 'Transcribing audio'
  // Cancel and Discard remove the button that was pressed. The keyboard then goes on from the named one, not from the top of the page.
  const refocus = useRef<{ from: Element; to: string } | null>(null)
  const thenFocus = (from: Element, to: string) => { refocus.current = { from, to } }
  useEffect(() => {
    const next = refocus.current, at = document.activeElement
    if (!next || at === next.from) return
    if (at && at !== document.body) { refocus.current = null; return }
    document.getElementById(next.to)?.focus({ preventScroll: true })
    if (document.activeElement?.id === next.to) refocus.current = null
  })
  // Says that the transcript is ready, once, after a run watched on this page. Failures and cancellations show their own message.
  const watchedRun = useRef(false), [spokenEnd, setSpokenEnd] = useState('')
  useEffect(() => {
    if (running) watchedRun.current = true
    else if (watchedRun.current) { watchedRun.current = false; setSpokenEnd(job?.status === 'completed' ? 'The transcript is ready.' : '') }
  }, [running, job?.status])
  // For screen readers: one message per stage. The visible line counts segments, which would be read out every second.
  const spokenStatus = !running ? '' : job?.cancel_requested ? 'Cancelling the transcription.' : job?.status === 'queued' ? 'The transcription is waiting in the queue.' : job?.diarize && progress === 100 ? 'Speaker labelling is running.' : 'The transcription is running.'
  const ignoredNotice = ignoredControlsMessage(shownJob?.ignored_controls)
  const languageHint = languageSaved && language === defaultLanguage ? (language === 'auto' ? 'Saved as your default. Auto-detect can pick the wrong language.' : 'Saved as your default for later visits.') : 'Detected automatically when enabled.'
  const storageText = historyOpen || (job?.id && !projectId) ? SAVE_TEXT[transcript.saveState] : projectId ? (projectDirty ? 'Unsaved edits · saved copy unchanged' : 'Saved in this browser') : 'Session only until you save'

  const refresh = useCallback(async () => {
    try { const data: any = await api('/api/health'); setHealth(data.status === 'ok' ? 'online' : 'offline'); setActiveJobs(typeof data.active_jobs === 'number' ? data.active_jobs : null) } catch { setHealth('offline') }
    try {
      const data: any = await api('/api/models')
      const loaded: Array<{model:string;compute_type:string;runtime?:string}> = Array.isArray(data.loaded_models) ? data.loaded_models : []
      const available = modelList(data)
      setLoadedModels(loaded)
      if (!available.length) available.push(...presets.map(m=>({...m})))
      // The remembered model can be gone, for example when its runtime was removed. Then the usual default applies.
      if (startModel && !startModel.custom && !available.some(item => item.id === startModel.id)) setSettings(current => current.model === startModel.id ? { ...current, model: 'small' } : current)
      setModels([...available, ...customModelsRef.current.filter(custom => !available.some(item => item.id === custom.id))]); if (Array.isArray(data.compute_types) && data.compute_types.length) setComputeTypes(data.compute_types)
      setModelsError('')
    } catch (e) { setModelsError(prettyError(e)) }
    try {
      const data: any = await api('/api/capabilities')
      setSpeakerSupport({ checked: true, available: Boolean(data.diarization?.available), reason: data.diarization?.reason || (data.diarization?.available ? null : 'Speaker labels are not available on this server.') })
      setAiSupport({ checked: true, available: Boolean(data.ai?.available), reason: data.ai?.reason || (data.ai?.available ? null : 'AI modes are not available on this server.') })
      setMediaCaps({ accepted_extensions: data.accepted_extensions, accepts_any_ffmpeg_decodable_media: data.accepts_any_ffmpeg_decodable_media })
      setEngineLimits(data.limits ?? null); if (Array.isArray(data.languages)) setLanguages(data.languages)
    } catch { setSpeakerSupport({ checked: true, available: false, reason: 'Could not read speaker label support from the local engine.' }); setAiSupport({ checked: true, available: false, reason: 'Could not read AI mode support from the local engine.' }) }
  }, [startModel])
  useEffect(() => { refresh(); const id = window.setInterval(refresh, 15000); return () => window.clearInterval(id) }, [refresh])
  // The engine frees its job slot when a run ends, so the button must not wait for the next poll.
  const slotTaken = running || batchRunning, slotWasTaken = useRef(false)
  useEffect(() => { if (slotWasTaken.current && !slotTaken) void refresh(); slotWasTaken.current = slotTaken }, [slotTaken, refresh])
  // A file dropped outside the dropzone must not make the browser open it and replace the workspace. Only the dropzone accepts files.
  useEffect(() => {
    const keepPageInPlace = (e: Event) => e.preventDefault()
    window.addEventListener('dragover', keepPageInPlace); window.addEventListener('drop', keepPageInPlace)
    return () => { window.removeEventListener('dragover', keepPageInPlace); window.removeEventListener('drop', keepPageInPlace) }
  }, [])
  useEffect(() => { if (audioUrl) return () => URL.revokeObjectURL(audioUrl) }, [audioUrl])
  useEffect(() => { setSettings(current => current.beam > beamMax ? { ...current, beam: beamMax } : current) }, [beamMax])
  const changeSettings = (change: Partial<RunSettings>) => { if (change.model) saveModel(change.model, customModelsRef.current.some(item => item.id === change.model)); setSettings(current => ({ ...current, ...change })); setProjectDirty(true) }
  const changeLanguage = (next: string) => { changeSettings({ language: next }); setDefaultLanguage(next); saveDefaultLanguage(next); setLanguageSaved(true) }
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
      else { writeRunningJob(null); if (isDone(found.status)) flash('This transcription finished while the page was closed.', 6000) }
      if (isActive(found.status) || isDone(found.status)) setJob(found)
    }).catch(e => { if ((e as { status?: number }).status === 404) writeRunningJob(null) })
  }, [health])
  const showCancelled = (ended: Job) => {
    setBusy(false); writeRunningJob(null)
    const kept = normalizeSegments(ended.segments)
    workspace.load(kept, { jobId: ended.id, editedAt: ended.edited_at })
    flash(kept.length ? `Transcription cancelled. Kept ${kept.length} segment${kept.length === 1 ? '' : 's'} transcribed so far.` : 'Transcription cancelled before any speech was transcribed.', 6000)
  }
  const jobRef = useRef(job)
  jobRef.current = job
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
        if ((e as { status?: number }).status === 404) { writeRunningJob(null); setBusy(false); setJob(prev => prev && { ...prev, status: 'failed', error: LOST_JOB_MESSAGE }); setError(LOST_JOB_MESSAGE); return }
        setBusy(false); setPollingPaused(true); setError(prettyError(e))
      }
    }
    void poll()
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [job?.id, running, pollingPaused])
  // Load the editable transcript once per job. AI results also replace `job`, and must never overwrite manual edits.
  const hydratedJobId = useRef<string | null>(null)
  useEffect(() => {
    if (!done || !job) return
    if (hydratedJobId.current === job.id) return
    writeRunningJob(null); setBusy(false)
    hydratedJobId.current = job.id
    const rows = jobRows(job)
    if (rows.length || job.has_audio) setUnsavedRecording(null)  // no speech found means the recording is still all there is
    if (rows.length) workspace.load(rows, { jobId: job.id, editedAt: job.edited_at ?? null })
  }, [done, job])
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
  const draft = drafts[0]
  const discardDraft = () => { if (draft) { dropDraft(draft); forgetDraft(draft) } }
  const workspaceAtRisk = () => Boolean(unsavedRecording || (projectDirty && file) || workspace.pendingEdits()?.local)
  // Restoring replaces the workspace, so work that exists only there needs a yes first.
  const requestRestoreDraft = () => { if (locked) return; const inConflict = workspace.saveState === 'conflict' && job?.id === draft?.jobId; if (inConflict || workspaceAtRisk()) setDraftConfirm(true); else void restoreDraft() }
  const restoreDraft = async () => {
    setDraftConfirm(false)
    if (!draft || locked) return
    const fromProject = projectOf(draft.jobId)
    if (fromProject) {
      const project = (await readProjects().catch(() => [])).find(item => item.id === fromProject)
      if (jobRef.current && isActive(jobRef.current.status)) return
      if (project) { await restoreProject(project, draft); return }
      clearWorkspace(); workspace.load(draft.baseline, { projectId: fromProject, from: draft }); workspaceNames.load(draft.names); forgetDraft(draft); setAwaitingAudio(true)
      flash('Restored the unsaved text. Its audio was not saved, so choose the file again to play it or save a project.', 7000); return
    }
    // The saved job brings its speaker names, file name and AI results. Without it only the text can be recovered.
    const found = await api<Job>(`/api/jobs/${encodeURIComponent(draft.jobId)}`).catch(() => null)
    if (jobRef.current && isActive(jobRef.current.status) || !stillOffered(draft)) return  // a run started, or another window took it, while this was loading
    // Audio in the workspace belongs to another file unless this draft is the transcript already on screen.
    if (jobRef.current?.id !== draft.jobId) clearWorkspace(); else workspace.load([], { settled: workspace.saveState === 'conflict' })  // asked about in a conflict; otherwise offered if they cannot be saved
    // The job is loaded from the draft here, so the effect above must not overwrite the edits.
    hydratedJobId.current = draft.jobId
    setJob({ ...(found ?? { id: draft.jobId, status: 'completed' }), segments: draft.baseline })
    workspace.load(draft.baseline, { jobId: draft.jobId, editedAt: draft.editedAt ?? null, from: draft }); workspaceNames.load(found?.speaker_names)
    setProjectDirty(true); forgetDraft(draft); setDraftOnlyJob(!found); setAwaitingAudio(!found)
    flash('Restored unsaved edits.')
  }
  const emptyWorkspace = () => { setError(''); setJob(null); workspace.load([]); workspaceNames.load(); setProjectId(''); setProjectName(''); setDraftOnlyJob(false); setAwaitingAudio(false); openedSavedAt.current = undefined }
  const applyFile = (f: File) => { emptyWorkspace(); setUnsavedRecording(recordings.current.has(f) ? f : null); setFile(f); setProjectDirty(true); setAudioUrl(URL.createObjectURL(f)); setPendingFile(null); setHeldRecording(held => held === f ? null : held) }
  // Recovered text without its audio keeps its place when the person picks the file it came from.
  const addAudio = (f: File) => { setFile(f); setAudioUrl(URL.createObjectURL(f)); setProjectDirty(true); setAwaitingAudio(false); flash('Audio added to the recovered transcript.') }
  const selectFile = (f?: File) => { if (!f || isProcessing) return; if (!isAcceptedMediaFile(f, mediaCaps)) { setError(f.size === 0 ? 'This file is empty. Choose a recording that contains audio.' : 'Choose an audio or video file such as WAV, MP3, M4A, FLAC, OGG, or MOV.'); return }; if (awaitingAudio && !recordings.current.has(f)) { addAudio(f); return }; if (workspaceAtRisk()) { setPendingFile(f); return }; applyFile(f) }
  // A recording exists nowhere else, so it is kept until it is used or discarded, and the page asks before closing.
  const addRecording = (recorded: File) => { recordings.current.add(recorded); setHeldRecording(recorded); selectFile(recorded) }
  useEffect(() => {
    if (!heldRecording && !unsavedRecording) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [heldRecording, unsavedRecording])
  const clearWorkspace = () => { emptyWorkspace(); setFile(null); setProjectDirty(false); setAudioUrl(''); setUnsavedRecording(null) }
  const removeCurrentFile = () => { clearWorkspace(); setRemoveConfirm(false) }
  const requestRemoveFile = () => { if (projectDirty && file) setRemoveConfirm(true); else removeCurrentFile() }
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDragging(false); if (!locked) selectFile(e.dataTransfer.files[0]) }
  const loadModel = async () => { setModelLoading(true); setError(''); try { await api('/api/models/load', sendJson('POST', { model, compute_type: effectiveCompute, runtime: selectedRuntime })); await refresh(); flash('Model is ready on this Mac.') } catch(e) { setError(prettyError(e)) } finally { setModelLoading(false) } }
  const rememberCustomModel = (id: string) => {
    const entry = customModel(id)
    customModelsRef.current = [...customModelsRef.current.filter(item => item.id !== id), entry]
    setModels(current => current.some(item => item.id === id) ? current : [...current, entry])
  }
  const addCustomModel = (id: string) => {
    if (!REPOSITORY_ID.test(id)) { setError('Enter a Hugging Face owner/repository ID, such as Systran/faster-whisper-large-v3.'); return false }
    rememberCustomModel(id); changeSettings({ model: id }); setError('')
    return true
  }
  const performTranscribe = async (forcedLanguage?: string) => {
    if (!file) { inputRef.current?.click(); return }
    if (health === 'offline') { setError('The local transcription service is offline. Start the backend and try again.'); return }
    setBusy(true); setError(''); setNotice(''); if (!segments.length) setJob(null)
    const sentLanguage = caps.languageHint === 'auto' ? 'auto' : (forcedLanguage ?? language)
    const body = new FormData(); body.append('file', file); body.append('model', model); body.append('runtime', selectedRuntime); body.append('compute_type', effectiveCompute); if (sentLanguage !== 'auto') body.append('language', sentLanguage); if (caps.beamSize) body.append('beam_size', String(beam)); if (caps.vad) body.append('vad_filter', String(vad)); if (caps.initialPrompt) body.append('initial_prompt', prompt); body.append('diarize', String(effectiveSpeakerSupport.available && labelSpeakers)); if (task === 'translate') body.append('task', task); if (keepAudio) body.append('keep_audio', 'true')
    try { const result: any = await api('/api/jobs', { method: 'POST', body }); const normalized = { ...result, id: String(result.id ?? result.job_id ?? result.job?.id ?? ''), status: String(result.status ?? result.job?.status ?? 'queued'), task } as Job; if (!normalized.id) throw new Error('The server started the job but did not return an ID.'); hydratedJobId.current = null; workspace.load([]); workspaceNames.load(); setProjectDirty(true); writeRunningJob({ id: normalized.id, language: sentLanguage }); setPollingPaused(false); setRunLanguage(sentLanguage); setDraftOnlyJob(false); if (forcedLanguage !== undefined) setSettings(current => ({ ...current, language: forcedLanguage })); setJob(normalized) } catch(e) { setError(prettyError(e)); setBusy(false); void refresh() }  // the transcript on screen stays: no run replaced it
  }
  const cancelJob = async () => { if (!job?.id) return; try { const next: any = await api(`/api/jobs/${encodeURIComponent(job.id)}/cancel`, { method: 'POST' }); const updated = { ...job, ...next, id: String(next.id ?? job.id) } as Job; setJob(updated); if (updated.status === 'cancelled') showCancelled(updated) /* it had not started, so it ends at once */ } catch (e) { setError(prettyError(e)) } }
  const transcribe = (forcedLanguage?: string) => { if (locked) return; if (!file) { inputRef.current?.click(); return }; if (segments.length) { setRerunLanguage(forcedLanguage); setRerunConfirm(true); return }; void performTranscribe(forcedLanguage) }
  const retryPolling = () => { setError(''); setPollingPaused(false); setBusy(true) }
  // A line found by the search stays listed while it is corrected, even once it no longer matches.
  const found = useRef({ search: '', ids: new Set<string>() })
  const filtered = useMemo(() => {
    const term = query.trim() ? query.toLowerCase() : '', search = `${historyOpen}:${shownJob?.id}:${term}`
    if (found.current.search !== search) found.current = { search, ids: new Set() }
    if (!term) return panelSegments
    const { ids } = found.current
    panelSegments.forEach(s => { if (s.text.toLowerCase().includes(term)) ids.add(s.id) })
    return panelSegments.filter(s => ids.has(s.id))
  }, [panelSegments, query, historyOpen, shownJob?.id])
  // Edits made in the workspace also change the open project's saved copy, so mark it.
  useEffect(() => { if (workspace.canUndo) setProjectDirty(true) }, [segments])
  const renameSpeaker = (label: string, name: string) => { naming.rename(label, name); if (!historyOpen) setProjectDirty(true) }
  const useSuggestedName = (label: string, name: string) => { if (panelSegments.some(s => s.speaker === label) && !(panelNames[label] ?? '').trim()) renameSpeaker(label, name.slice(0, MAX_SPEAKER_NAME)) }
  const aiReady = Boolean(shownJob?.id) && isDone(shownJob?.status) && panelSegments.length > 0
  const aiKey = (jobId: string, mode: AiMode) => `${jobId}:${mode}`
  const aiResultFor = (mode: AiMode) => shownJob?.ai_results?.find(item => item.mode === mode)
  const aiCurrentKey = shownJob?.id && aiMode !== 'off' ? aiKey(shownJob.id, aiMode) : ''
  // The transcript as the person sees it now, in the shape the AI route receives.
  const aiTranscript = (mode: AiMode) => panelSegments.map(s => ({ ...(s.speaker ? { speaker: speakerDisplayName(s.speaker, panelNames) } : {}), text: s.text, ...(mode === 'summary' || mode === 'action_items' ? {} : { start: s.start }) }))
  // A result is stale when the transcript it was written from has since changed (edits, or a speaker renamed).
  const aiStale = (mode: AiMode) => {
    if (mode === 'off' || !shownJob?.id) return false
    const sent = aiSourceRef.current.get(aiKey(shownJob.id, mode))
    if (sent !== undefined) return sent !== JSON.stringify(aiTranscript(mode))
    // A result loaded from History was not sent in this session, so compare with the digest saved with it.
    const digest = aiResultFor(mode)?.source_digest
    return digest !== undefined && digest !== transcriptDigest(aiTranscript(mode))
  }
  const runAi = async (mode: Exclude<AiMode, 'off'>) => {
    const jobId = shownJob?.id
    if (!jobId) return
    const key = aiKey(jobId, mode)
    if (aiBusy.includes(key)) return
    const controller = new AbortController()
    aiControllers.current.set(key, controller)
    setAiBusy(list => [...list, key]); setAiError(null)
    const sent = aiTranscript(mode)
    const sentWith = JSON.stringify(sent)
    try {
      const result = await api<AiResult>(`/api/jobs/${encodeURIComponent(jobId)}/ai`, { ...sendJson('POST', { mode, segments: sent }), signal: controller.signal })
      // A cancelled request must not save its result, even if the response arrived before the abort took effect.
      if (controller.signal.aborted) return
      aiSourceRef.current.set(key, sentWith)
      updateJob(jobId, prev => ({ ...prev, ai_results: [...(prev.ai_results ?? []).filter(item => item.mode !== mode), result] }))
    } catch (e) {
      if (controller.signal.aborted) return
      setAiError({ key, message: prettyError(e) })
    } finally {
      if (aiControllers.current.get(key) === controller) aiControllers.current.delete(key)
      setAiBusy(list => list.filter(item => item !== key))
    }
  }
  // Cancel aborts the in-flight request and drops it: no result, no error, no saved draft.
  const cancelAi = (mode: AiMode) => {
    const jobId = shownJob?.id
    if (mode === 'off' || !jobId) return
    const key = aiKey(jobId, mode)
    const controller = aiControllers.current.get(key)
    if (!controller) return
    aiControllers.current.delete(key)
    controller.abort()
    setAiBusy(list => list.filter(item => item !== key))
  }
  const selectAiMode = (next: AiMode) => {
    // Choosing Off drops a pending request for the mode being left, exactly like Cancel does.
    if (next === 'off' && aiMode !== 'off') cancelAi(aiMode)
    setAiMode(next); setAiError(null)
    if (next === 'off' || !shownJob?.id || aiResultFor(next)) return
    void runAi(next)
  }
  const copyAi = async (text: string) => { try { await navigator.clipboard.writeText(text); flash('AI result copied to clipboard.') } catch { setError('Clipboard access was blocked by the browser.') } }
  const copy = async () => { try { await navigator.clipboard.writeText(toTxt(panelSegments, panelNames)); flash('Transcript copied to clipboard.') } catch { setError('Clipboard access was blocked by the browser.') } }
  const refreshProjects = async () => { setProjectListLoading(true); setProjectError(''); try { setProjectList(await readProjects()) } catch (e) { setProjectError(prettyError(e)) } finally { setProjectListLoading(false) } }
  const projectSettings = { ...settings, translate, labelSpeakers }
  const beginSave = () => {
    if (!file) { setError('Choose an audio file before saving a project.'); return }
    if (running || busy || modelLoading) { setError('Wait for the current operation to finish before saving this project.'); return }
    setError(''); setProjectError(''); setProjectNameInput(projectName || file.name.replace(/\.[^.]+$/, '')); setSaveClash(false); setSaveOpen(true)
  }
  const commitSave = async (choice?: 'replace' | 'copy') => {
    if (!file) return
    const name = projectNameInput.trim()
    if (!name) { setProjectError('Enter a name for this project.'); return }
    if (savingRef.current) return
    savingRef.current = true; setSavingProject(true)
    try {
      const previous = projectId ? (await readProjects()).find(p=>p.id===projectId) : undefined
      if (!choice && previous && openedSavedAt.current !== undefined && previous.savedAt !== openedSavedAt.current) { setSaveClash(true); return }
      const target = choice === 'copy' ? '' : projectId
      const project: Project = { id: target || (crypto.randomUUID?.() ?? `project-${Date.now()}-${Math.random().toString(36).slice(2)}`), schemaVersion: 1, name: choice === 'copy' ? `${name.slice(0, 90)} (copy)` : name, audio: file.slice(0,file.size,file.type || 'application/octet-stream'), fileName: file.name, mimeType: file.type || 'application/octet-stream', settings: projectSettings, segments: segments.map(({id,start,end,text,speaker})=>({id,start,end,text,...(speaker?{speaker}:{})})), speakerNames: cleanSpeakerNames(speakerNames), createdAt: previous?.createdAt ?? Date.now(), savedAt: Date.now(), duration: workspacePlayer.duration || undefined }
      await writeProject(project); workspace.savedAsProject(project.id, project.savedAt); setUnsavedRecording(null); openedSavedAt.current = project.savedAt; setSaveClash(false); setProjectId(project.id); setProjectName(project.name); setProjectDirty(false); setSaveOpen(false); flash('Project saved in this browser on this Mac.'); await refreshProjects()
    } catch (e) { const message = e instanceof DOMException && e.name === 'QuotaExceededError' ? 'Browser storage is full. Delete an older project or free space, then try again.' : prettyError(e); setProjectError(message) } finally { savingRef.current = false; setSavingProject(false) }
  }
  const openLibrary = async () => { if (isProcessing) { setError('Wait for the current operation to finish before opening a project.'); return }; setLibraryOpen(true); setError(''); await refreshProjects() }
  const activateProject = (project: Project) => { if (isProcessing) { setError('Wait for the current operation to finish before opening a project.'); return }; setLibraryOpen(false); if (workspaceAtRisk()) setPendingOpen(project); else void restoreProject(project) }
  const restoreProject = async (project: Project, chosen?: Draft) => {
    try {
      const ofProject = (item: Draft) => Boolean(project.id) && item.jobId === projectKey(project.id)
      const recovered = chosen ?? drafts.find(ofProject) ?? (await abandonedDrafts()).find(ofProject)
      const savedRows = normalizeSegments(project.segments)
      // Recovered edits belong to the save they were made on, so a newer save by another window is still noticed.
      const madeOn = recovered ? recovered.editedAt ?? (sameTranscript(recovered.baseline, savedRows) ? project.savedAt : 0) : project.savedAt
      if (project.schemaVersion !== 1 || !(project.audio instanceof Blob) || !project.settings || !Array.isArray(project.segments)) throw new Error('This saved project uses an unsupported or incomplete format.')
      const restoredFile = new File([project.audio], project.fileName, {type:project.mimeType})
      emptyWorkspace(); setAudioUrl(URL.createObjectURL(project.audio)); setFile(restoredFile); setUnsavedRecording(null); workspace.load(savedRows, { projectId: project.id || `import-${Date.now()}`, editedAt: madeOn, names: project.speakerNames, from: recovered }); workspaceNames.load(recovered?.names ?? project.speakerNames); setBusy(false); setPollingPaused(false); setDraftOnlyJob(false)
      if (!models.some(item=>item.id===project.settings.model) && REPOSITORY_ID.test(project.settings.model)) rememberCustomModel(project.settings.model)
      const { translate: savedTranslate, labelSpeakers: savedLabels, ...runSettings } = project.settings
      setSettings(runSettings); setTranslate(savedTranslate ?? false); setLabelSpeakers(savedLabels ?? false)
      openedSavedAt.current = project.id ? madeOn : undefined
      setProjectId(project.id); setProjectName(project.name); setProjectDirty(Boolean(recovered)); setPendingOpen(null); setLibraryOpen(false); setError(''); if (recovered) forgetDraft(recovered); flash(recovered ? `Opened “${project.name}” with the unsaved edits from your last visit. Save changes to keep them.` : project.id ? `Opened “${project.name}” from local browser storage.` : `Imported “${project.name}” from a project file. Save it to keep a copy in this browser.`)
    } catch (e) { setError(prettyError(e)); setPendingOpen(null) }
  }
  const exportProjectFile = () => {
    if (!file) { setError('Choose an audio file before exporting a project.'); return }
    if (running || busy || modelLoading) { setError('Wait for the current operation to finish before exporting this project.'); return }
    try {
      const name = projectName.trim() || file.name.replace(/\.[^.]+$/, '')
      const saved = projectId ? projectList.find(p=>p.id===projectId) : undefined
      const blob = encodeProjectFile({ name, createdAt: saved?.createdAt ?? Date.now(), savedAt: Date.now(), duration: workspacePlayer.duration || undefined,
        settings: projectSettings, segments: segments.map(({start,end,text,speaker})=>({start,end,text,...(speaker?{speaker}:{})})), speakerNames: cleanSpeakerNames(speakerNames),
        audio: file, fileName: file.name, mimeType: file.type || 'application/octet-stream' })
      saveBlob(blob, projectFileName(name)); setUnsavedRecording(null)
      flash(`Exported “${name}” as a project file.`)
    } catch (e) { setError(e instanceof ProjectFileError ? e.message : prettyError(e)) }
  }
  const importProjectFile = async (picked: File) => {
    if (isProcessing) { setError('Wait for the current operation to finish before importing a project.'); return }
    setError(''); setProjectError('')
    try {
      const { manifest, audio } = await decodeProjectFile(picked)
      // An empty id marks an imported copy that is not in browser storage until the user saves it.
      const project: Project = { id: '', schemaVersion: 1, name: manifest.name, audio, fileName: manifest.audio.fileName, mimeType: manifest.audio.mimeType,
        settings: manifest.settings, segments: manifest.segments.map((s,i)=>({id:String(i), ...s})), speakerNames: manifest.speakerNames ?? {}, createdAt: manifest.createdAt, savedAt: manifest.savedAt, duration: manifest.duration }
      if (workspaceAtRisk()) setPendingOpen(project); else await restoreProject(project)
    } catch (e) { setError(e instanceof ProjectFileError ? e.message : prettyError(e)) }
  }
  const confirmDeleteProject = async () => {
    if (!deleteTarget) return
    try { await removeProject(deleteTarget.id); if (projectId===deleteTarget.id) { setProjectId(''); setProjectName(''); setProjectDirty(Boolean(file)) }; setDeleteTarget(null); await refreshProjects(); flash('Saved project deleted from this browser.') } catch (e) { setProjectError(prettyError(e)); setDeleteTarget(null) }
  }
  const showView = (history: boolean) => {
    if (history === historyOpen) return
    workspacePlayer.pause(); void workspace.flush(); void workspaceNames.flush(); saved.load([]); savedNames.load()
    setHistoryOpen(history); setViewed(null); setQuery(''); setActiveSegmentId(null)
  }
  const beforeRead = async () => { await Promise.all([saved.flush(), savedNames.flush(), workspace.flush(), workspaceNames.flush()]) }
  const openHistoryJob = (found: Record<string, unknown>) => {
    const next = { ...found, id: String(found.id ?? '') } as Job
    // Reopening the transcript on screen must not drop edits the engine has not taken, such as those in a conflict.
    if (saved.pendingEdits()?.jobId === next.id) return
    setViewed(next); setQuery(''); setActiveSegmentId(null)
    const inWorkspace = workspace.pendingEdits()
    const mine = inWorkspace?.jobId === next.id ? inWorkspace : null, left = mine ? undefined : drafts.find(item => item.jobId === next.id), kept = mine ?? left
    if (kept) { saved.load(kept.baseline, { jobId: next.id, editedAt: kept.editedAt ?? null, unsaved: kept.segments, from: left }); if (left) forgetDraft(left); flash('Your unsaved edits to this transcript are back. Undo removes them.', 7000) }
    else saved.load(normalizeSegments(next.segments), { jobId: next.id, editedAt: next.edited_at ?? null })
    // Only now: loading hands edits to the previous transcript back to the workspace, which needs its old value.
    handedOver.current = job?.id === next.id ? workspace.latest.current : null
    savedNames.load(next.speaker_names)
  }
  // Another window saved this transcript first, and the person chose its version.
  const reloadTranscript = async () => { if (!shownJob?.id) return; try { const found = await api<Job>(`/api/jobs/${encodeURIComponent(shownJob.id)}`); updateJob(found.id, prev => ({ ...prev, ...found })); const version = { jobId: found.id, editedAt: found.edited_at ?? null, settled: true }; transcript.load(jobRows(found), version); if (historyOpen && job?.id === found.id) workspace.load(jobRows(found), version) } catch (e) { setError(prettyError(e)) } }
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
  const deleteAudio = async () => { setAudioConfirm(false); if (!viewed) return; try { await api(audioPath(viewed.id), { method: 'DELETE' }); updateJob(viewed.id, prev => ({ ...prev, has_audio: false })); flash('Audio deleted. The transcript is still saved.') } catch (e) { setError(prettyError(e)) } }
  // Moves the keyboard-active segment and seeks the audio to its start. With no active segment, the first press picks the one at the playhead.
  const moveActiveSegment = (step: 1 | -1) => {
    if (!filtered.length) return
    const current = filtered.findIndex(s => s.id === activeSegmentId)
    let base = 0
    filtered.forEach((s, i) => { if (s.start <= player.currentTime) base = i })
    const next = current < 0 ? base : Math.min(filtered.length - 1, Math.max(0, current + step))
    setActiveSegmentId(filtered[next].id); player.seek(filtered[next].start)
  }
  const handleKey = (e: globalThis.KeyboardEvent) => {
    const target = e.target as HTMLElement
    const command = e.metaKey || e.ctrlKey
    // Cmd/Ctrl+F jumps to the transcript search from anywhere in the app, except dialogs.
    if (command && !e.altKey && e.key.toLowerCase() === 'f' && !target.closest('dialog[open]') && searchRef.current) { e.preventDefault(); searchRef.current.focus(); searchRef.current.select(); return }
    if (e.defaultPrevented||target.closest('dialog[open]')||target.matches('input,textarea,select,[contenteditable="true"]')||target.isContentEditable)return
    if (e.key === 'Escape' && query) setQuery('')
    if (command && !e.altKey && e.key.toLowerCase() === 'z' && panelSegments.length) { e.preventDefault(); if (e.shiftKey) transcript.redo(); else transcript.undo(); return }
    // Space keeps its native behaviour on buttons and links, so keyboard users can still activate them.
    if (e.key === ' ' && player.src && !target.closest('button,a,summary,[role="button"],[role="switch"],[role="checkbox"]')) { e.preventDefault(); player.toggle(); return }
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !e.altKey && !command && filtered.length) { e.preventDefault(); moveActiveSegment(e.key === 'ArrowDown' ? 1 : -1); return }
    if (e.key==='Enter' && command && !historyOpen && (!isProcessing||pollingPaused)) { e.preventDefault(); if (pollingPaused) retryPolling(); else transcribe() }
  }
  // Shortcuts listen on the window, so they also work when focus is on the page body (for example after clicking a heading).
  const keyHandler = useRef(handleKey)
  useEffect(() => { keyHandler.current = handleKey })
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => keyHandler.current(e)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const emptyState = () => {
    const state = (title: string, body: React.ReactNode, orb = '', icon = <AudioLines size={23}/>) => <><div className={cx('empty-orb', orb)}>{icon}</div><h3>{title}</h3><p>{body}</p></>
    if (historyOpen) {
      if (!viewed) return state('Choose a saved transcript', 'Pick one from the list to read, edit or export it here.')
      if (viewedStatus === 'completed') return state('No speech segments found', 'This saved job completed without returning transcript text.')
      return state('Nothing to read yet', isActive(viewedStatus) ? 'This job has not finished yet. Open it again once it completes.' : viewed.error ? String(viewed.error) : 'No transcript text was saved for this job.')
    }
    if (panelRunning) return state('Your words are on their way', 'Each line appears here as soon as it is transcribed.')
    if (done) return state('No speech segments found', 'The job completed without returning transcript text.')
    if (job && /failed|error/i.test(job.status)) return state('Transcription didn’t finish', error || job.error || 'Check the local engine and retry.', 'warning-orb', <X size={21}/>)
    return state('Your transcript will appear here', 'Choose or record audio, then transcribe it. You can edit every line, and edits are saved on this Mac.')
  }
  const messages = <>
    {error&&<div className="alert error-alert" role="alert"><div><strong>Something needs attention</strong><span>{error}</span></div><button className="icon-button" onClick={()=>setError('')} aria-label="Dismiss error"><X size={16}/></button></div>}
    <div className="sr-only" role="status">{spokenStatus || spokenEnd}</div>
    {notice&&<div className="alert success-alert" role="status"><Check size={16}/>{notice}</div>}
  </>
  const recordingWarning = unsavedRecording ? ' The recording in the workspace is not saved anywhere else and will be lost.' : ''
  const engineText = health==='online'?'Local engine ready':health==='offline'?'Engine offline':'Connecting to engine…'
  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><AudioLines size={21}/></div><div><strong>STT Studio</strong><span>Local transcription</span></div></div>
      <nav aria-label="Main"><button type="button" className={cx('nav-item',!historyOpen&&'active')} aria-label="Workspace" aria-current={historyOpen?undefined:'page'} onClick={()=>showView(false)}><AudioLines size={17}/><span>Workspace</span></button><button type="button" className={cx('nav-item',historyOpen&&'active')} aria-label="History" aria-current={historyOpen?'page':undefined} onClick={()=>showView(true)}><History size={17}/><span>History</span></button></nav>
      <div className="sidebar-bottom"><div className="privacy-card"><div className="privacy-icon"><ShieldCheck size={17}/></div><div><strong>Private by design</strong><p>Audio stays on your Mac. Transcript text leaves only when you choose an AI mode.</p></div></div><div className="service-row"><span className={cx('status-led',health==='online'&&'is-online',health==='checking'&&'is-checking',health==='offline'&&'is-offline')}/><span className="service-text" aria-live="polite">{engineText}</span><button className="icon-button micro" onClick={refresh} aria-label="Reconnect to local engine" title="Reconnect to local engine"><Activity size={14}/></button></div></div>
    </aside>
    <main className="main-area">
      <header className="topbar"><div className="breadcrumb">{historyOpen ? 'History' : 'Workspace'} <span>/</span> <strong>{historyOpen ? (viewed ? viewedName || 'Untitled audio' : 'Saved transcripts') : <>{projectName || workspaceFilename || 'New transcription'}{projectDirty&&projectId&&<i className="dirty-mark" title="Unsaved project changes"> •</i>}</>}</strong></div>
        {!historyOpen&&<div className="top-actions"><button className="top-action" onClick={openLibrary} disabled={locked||savingProject} aria-label="Open project" title="Open project"><FolderOpen size={15}/><span>Open project</span></button><button className="top-action" onClick={()=>importRef.current?.click()} disabled={locked||savingProject} aria-label="Import project file" title="Import project file"><Upload size={15}/><span>Import file</span></button><button className="top-action" onClick={exportProjectFile} disabled={!file||locked||savingProject} aria-label="Download project file" title="Download project file"><Download size={15}/><span>Download file</span></button><button className="top-action save-action" onClick={beginSave} disabled={!file||locked||savingProject} aria-label={projectId?'Save changes':'Save project'} title={projectId?'Save changes':'Save project'}><Save size={15}/><span>{projectId?'Save changes':'Save project'}</span></button></div>}
      </header>
      <div className="workspace-content"><div className="page-heading"><h1>{historyOpen ? 'History' : 'Transcription workspace'}</h1><p className="page-subtitle">{historyOpen ? 'Transcripts stay on this Mac until you delete them. Search, edit and export them here.' : 'Accurate speech recognition, entirely on your device.'}</p></div>
        <div className="work-grid">
          <section className="left-column" hidden={historyOpen} aria-label="Audio and settings">
            <div className="panel source-panel"><div className="panel-heading"><div className="step-icon"><FileAudio2 size={14}/></div><div><h2>Choose an audio file</h2><p>Drop it in, browse your Mac, or record now.</p></div></div>
              <div className={cx('dropzone',dragging&&'dragging',file&&'has-file',isProcessing&&'locked')} aria-disabled={isProcessing} onDrop={onDrop} onDragOver={e=>{e.preventDefault();if(!locked)setDragging(true)}} onDragLeave={()=>setDragging(false)}>
                <input ref={inputRef} type="file" accept={fileAcceptAttribute(mediaCaps)} onChange={(e:ChangeEvent<HTMLInputElement>)=>{selectFile(e.target.files?.[0]);e.target.value=''}} hidden disabled={locked}/>
                {file ? <><div className="file-type-icon"><FileAudio2 size={23}/></div><div className="file-copy"><strong title={file.name}>{file.name}</strong><span>{fmtBytes(file.size)} <i/> {isProcessing?'Transcription in progress':'Ready to transcribe'}</span></div><button className="icon-button" disabled={locked} onClick={requestRemoveFile} aria-label="Remove selected audio"><X size={17}/></button></> : <><div className="upload-icon"><Upload size={20}/></div><div className="drop-copy"><strong>Drop audio file here</strong><span>or <button className="text-button" onClick={()=>inputRef.current?.click()} disabled={locked}>browse files</button></span><span className="formats">WAV, MP3, M4A, FLAC, OGG and most video files</span></div></>}
              </div>
              <Recorder disabled={isProcessing||Boolean(heldRecording)} onRecorded={addRecording} onError={setError} onActiveChange={setRecording}/>
              {heldRecording&&<div className="alert held-recording" role="group" aria-label="Unused recording"><div><strong>Recording not used yet</strong><span>{heldRecording.name}</span></div><button type="button" className="button-secondary" onClick={()=>selectFile(heldRecording)} disabled={locked}>Use it</button><button type="button" className="button-secondary" onClick={()=>saveBlob(heldRecording,heldRecording.name)}>Download</button><button type="button" className="button-secondary" onClick={e=>{thenFocus(e.currentTarget,'record-button');setHeldRecording(null)}}>Discard</button></div>}
              {workspacePlayer.src&&<AudioPlayer player={workspacePlayer} name={workspaceFilename}/>}
              {audioUrl&&file&&<Waveform file={file} segments={segments} duration={workspacePlayer.duration} currentTime={workspacePlayer.currentTime} onSeek={workspacePlayer.seek}/>}
            </div>
            <ConfigPanel settings={settings} onChange={changeSettings} models={models} computeTypes={computeTypes} languages={languages} beamMax={beamMax} languageHint={languageHint} onLanguage={changeLanguage} translate={translate} onTranslate={value=>{setTranslate(value);setProjectDirty(true)}} keepAudio={keepAudio} onKeepAudio={setKeepAudio} labelSpeakers={labelSpeakers} speakerSupport={effectiveSpeakerSupport} onLabelSpeakers={setLabelSpeakers} onAddModel={addCustomModel} disabled={isProcessing} offline={health==='offline'} loaded={modelIsLoaded} loading={modelLoading} onLoad={()=>void loadModel()}/>
            <div className="run-dock">
            {!historyOpen&&messages}
            <div className="run-row"><div className="run-note"><ShieldCheck size={15}/><span>Processing happens entirely on this device</span></div><button id="run-button" className="button-primary" onClick={()=>{if(pollingPaused)retryPolling();else if(!busy&&!engineBusy)transcribe()}} /* aria-disabled while a run goes on, so the button keeps the keyboard focus */ aria-disabled={!pollingPaused&&(busy||engineBusy)} disabled={!pollingPaused&&!busy&&!engineBusy&&(locked||!file)} title={engineBusy&&!pollingPaused?'The engine is busy with other jobs. Wait until a slot is free.':undefined}>{pollingPaused?<Activity size={16}/>:busy?<LoaderCircle size={16} className="spin"/>:<Mic2 size={16}/>}{pollingPaused?'Retry status check':busy?'Transcribing…':engineBusy?'Engine busy':'Transcribe audio'}{!busy&&!pollingPaused&&!engineBusy&&<span className="shortcut">⌘ ↵</span>}</button></div>
            </div>
            {engineBusy&&<p className="field-hint engine-busy-note">The local engine is at its job limit. Wait for a transcription to finish.</p>}
            {batchRunning&&<p className="field-hint batch-running-note">A batch is running. Wait for it to finish, or cancel it in the batch queue, before transcribing a single file.</p>}
            {draft&&<div className="alert success-alert" role="status"><div><strong>Recovered unsaved edits</strong><span>Restore them to keep working, or discard this draft.</span></div><button className="button-secondary" onClick={requestRestoreDraft} disabled={locked} title={locked?'Wait for the current work to finish.':undefined}>Restore</button><button className="button-secondary" onClick={discardDraft}>Discard</button></div>}
            {modelsError&&health==='online'&&<p className="subtle-error">Model list unavailable. Showing common models.</p>}
            <ModelStorage models={models} online={health !== 'offline'} busy={isProcessing} onChanged={() => void refresh()}/>
          </section>
          {historyOpen && <HistoryPanel online={health !== 'offline'} activeId={viewed?.id} activeHasAudio={viewed?.has_audio} beforeRead={beforeRead} messages={messages} onOpen={openHistoryJob} onDeleted={id => { if (viewed?.id === id) { setViewed(null); saved.discard() } if (job?.id === id) { const project = projectId ? projectList.find(item => item.id === projectId) : undefined; workspace.detach(project && { id: project.id, rows: normalizeSegments(project.segments), names: project.speakerNames, savedAt: openedSavedAt.current }); updateJob(id, prev => ({ ...prev, has_audio: false })) } void dropDraftsOf(id); setDrafts(list => list.filter(item => item.jobId !== id)) }}/>}
          <section className="panel transcript-panel" aria-labelledby="transcript-heading"><div className="transcript-head"><div className="transcript-title"><h2 id="transcript-heading">{historyOpen ? 'Saved transcript' : 'Transcript'}</h2>{panelSegments.length>0&&<span className="segment-count">{panelSegments.length} {panelSegments.length===1?'segment':'segments'}</span>}{shownJob?.task==='translate'&&<span className="segment-count">Translated to English</span>}</div><div className="output-actions"><button className="icon-button" disabled={!panelSegments.length} onClick={copy} title="Copy transcript" aria-label="Copy transcript"><Copy size={16}/></button><ExportMenu cancelled={shownJob?.status === 'cancelled'} rows={panelSegments} names={panelNames} filename={panelFilename} onError={e=>setError(prettyError(e))}/></div></div>
              {historyOpen&&viewed&&(viewed.has_audio
                ? <div className="saved-audio"><AudioPlayer player={savedPlayer} name={viewedName}/><button type="button" className="icon-button" onClick={()=>setAudioConfirm(true)} aria-label="Delete the kept audio" title="Delete the kept audio"><Trash2 size={16}/></button></div>
                : <div className="history-banner"><HardDrive size={14}/><span>The audio was not kept, so there is no playback. Turn on “Keep the audio in History” before a run to keep it.</span></div>)}
              {(!historyOpen||viewed)&&<AiModes support={effectiveAiSupport} ready={aiReady} mode={aiMode} result={aiMode==='off'?undefined:aiResultFor(aiMode)} stale={aiStale(aiMode)} pending={Boolean(aiCurrentKey)&&aiBusy.includes(aiCurrentKey)} error={aiCurrentKey&&aiError?.key===aiCurrentKey?aiError.message:''} saved={shownJob?.ai_results?.map(item=>item.mode)} onSelect={selectAiMode} onRun={()=>{if(aiMode!=='off')void runAi(aiMode)}} onCancel={()=>cancelAi(aiMode)} onCopy={text=>void copyAi(text)} onSeek={player.src?player.playAt:undefined} onUseName={useSuggestedName} namedLabels={panelNames}/>}
              {!panelRunning&&(diarizationReport?.status==='failed'||(diarizationReport?.status==='completed'&&diarizationReport.reason))&&<div className="speaker-failure"><strong>Speaker labels could not be produced.</strong><span>{diarizationReport.reason || 'No reason was given.'}</span><span>The transcript is still usable.</span></div>}
              {!panelRunning&&audioDamaged&&<div className="speaker-failure" role="note"><strong>Some of this recording could not be read.</strong><span>{audioDamaged}</span></div>}
              {ignoredNotice&&<p className="field-hint ignored-controls-note" role="status">{ignoredNotice}</p>}
              {!historyOpen&&done&&runLanguage==='auto'&&detectedCode&&<p className="field-hint detected-language">Detected: {languageName(detectedCode)}</p>}
              {languageMismatch&&<div className="language-note"><span>{`Auto-detect chose ${languageName(detectedCode)}, but your default is ${languageName(defaultLanguage)}. Check the transcript, or re-run in ${languageName(defaultLanguage)}.`}</span><button className="button-secondary" onClick={()=>transcribe(defaultLanguage)} disabled={locked||!file}>Re-run in {languageName(defaultLanguage)}</button></div>}
              {panelRunning&&<div className="progress-card"><div className="progress-top"><div className="progress-status"><LoaderCircle size={15} className="spin"/><span>{statusLine}</span></div>{progress!==null&&<strong>{progress}%</strong>}</div>{progress!==null?<div className="progress-bar"><span style={{width:`${progress}%`}}/></div>:<div className="progress-bar indeterminate"><span/></div>}<div className="progress-bottom"><span>{workspaceFilename}</span><span>{progress===null?'Progress details unavailable':'You can reload this page; the run continues'}</span></div><div className="progress-actions"><button className="button-secondary" onClick={e=>{thenFocus(e.currentTarget,'run-button');void cancelJob()}} disabled={Boolean(job?.cancel_requested)}><X size={13}/> {job?.cancel_requested?'Cancelling…':'Cancel transcription'}</button></div></div>}
              {panelRunning&&partialRows.length>0&&<div className="partial-transcript" aria-live="polite"><div className="partial-head">Live partial transcript · read-only until the job finishes, then speaker names can be added</div>{partialRows.map((s,i)=><div className="partial-row" key={i}><span className="partial-time">{timecode(s.start)}</span><p><SpeakerTag speaker={s.speaker} labels={partialLabels} names={speakerNames}/><bdi>{s.text}</bdi></p></div>)}</div>}
              {!panelSegments.length ? <div className="transcript-empty">{emptyState()}</div>
                : <TranscriptEditor key={shownJob?.id ?? (projectId || 'workspace')} transcript={transcript} filtered={filtered} query={query} onQuery={setQuery} searchRef={searchRef} names={panelNames} namesUnsaved={naming.unsaved} onRename={renameSpeaker} player={player} editable={historyOpen?viewedEditable:!isProcessing} busy={panelRunning} selectedId={activeSegmentId} storageText={storageText} onReload={()=>void reloadTranscript()} onRestore={transcript.editedAt?()=>setRestoreConfirm(true):undefined}/>}
          </section>
        </div>
        <div hidden={historyOpen}><BatchPanel visible={!historyOpen} beforeRead={beforeRead} settings={{ model, runtime: selectedRuntime, compute: effectiveCompute, language: caps.languageHint === 'auto' ? 'auto' : language, translate: task === 'translate', keepAudio, ...(caps.beamSize ? { beam } : {}), ...(caps.vad ? { vad } : {}), ...(caps.initialPrompt ? { prompt } : {}) }} online={health==='online'} disabled={locked} speakerSupport={effectiveSpeakerSupport} labelSpeakers={labelSpeakers} onLabelSpeakersChange={setLabelSpeakers} onRunningChange={setBatchRunning} mediaCaps={mediaCaps} maxBatchFiles={maxBatchFiles}/></div>
        <footer className="app-footer"><span><ShieldCheck size={14}/> Your audio never leaves this Mac</span><span>STT Studio</span></footer>
      </div>
    </main>
    <input ref={importRef} type="file" accept={PROJECT_FILE_EXTENSION} hidden aria-label="Project file to import" onChange={(e:ChangeEvent<HTMLInputElement>)=>{const picked=e.target.files?.[0]; e.target.value=''; if (picked) void importProjectFile(picked)}}/>
    <Modal open={restoreConfirm} title="Restore the original transcript?" onClose={()=>setRestoreConfirm(false)}>
      <p className="dialog-copy">Every edit to this transcript is removed and the engine’s first version comes back. Speaker names and AI results stay. This cannot be undone.</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setRestoreConfirm(false)}>Keep my edits</button><button className="button-danger" onClick={()=>void restoreOriginal()}>Restore the original</button></div>
    </Modal>
    <Modal open={audioConfirm} title="Delete the kept audio?" onClose={()=>setAudioConfirm(false)}>
      <p className="dialog-copy">The stored copy of “{viewedName}” is removed from this Mac. The transcript stays. This cannot be undone.</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setAudioConfirm(false)}>Cancel</button><button className="button-danger" onClick={()=>void deleteAudio()}><Trash2 size={14}/> Delete audio</button></div>
    </Modal>
    <Modal open={saveOpen} title={projectId?'Save project changes':'Save a local project'} onClose={()=>{if(!savingProject)setSaveOpen(false)}}>
      <form onSubmit={e=>{e.preventDefault();void commitSave()}}>
        <p className="dialog-copy">The audio file, transcript edits, and transcription settings will be saved in this browser on this Mac. Nothing is uploaded. Saving a project is always manual. Browser cleanup or clearing site data may remove saved projects. Export transcript files separately for a text or caption backup; transcript exports do not include audio or settings.</p>
        <label className="dialog-label" htmlFor="project-name">Project name</label><input id="project-name" className="dialog-input" data-autofocus maxLength={100} value={projectNameInput} onChange={e=>setProjectNameInput(e.target.value)} placeholder="Give this project a name"/>
        {saveClash&&<div className="dialog-error" role="alert">This project was saved in another window after you opened it. Replacing it removes that version. Save a copy to keep both.</div>}
        {projectId&&!saveClash&&<p className="dialog-note">This replaces the saved version of “{projectName}” with the current workspace contents.</p>}
        {projectError&&<div className="dialog-error" role="alert">{projectError}</div>}
        <div className="dialog-actions"><button type="button" className="button-secondary" onClick={()=>setSaveOpen(false)} disabled={savingProject}>Cancel</button>{saveClash?<><button type="button" className="button-danger" onClick={()=>void commitSave('replace')} disabled={savingProject}>Replace that version</button><button type="button" className="button-primary" onClick={()=>void commitSave('copy')} disabled={savingProject}>Save a copy</button></>:<button type="submit" className="button-primary" disabled={savingProject}><Save size={15}/>{savingProject?'Saving…':projectId?'Save changes':'Save project'}</button>}</div>
      </form>
    </Modal>
    <Modal open={libraryOpen} title="Local projects" onClose={()=>setLibraryOpen(false)} wide>
      <p className="dialog-copy">Projects are stored only in this browser for this local app address on this Mac. Browser cleanup or clearing site data may remove them. Opening restores audio, transcript edits, and settings; Export transcript files separately for a text or caption backup; transcript exports do not include audio or settings.</p>
      {projectError&&<div className="dialog-error" role="alert">{projectError}</div>}{projectListLoading?<div className="project-loading"><LoaderCircle size={18} className="spin"/> Reading local projects…</div>:!projectList.length?<div className="project-library-empty"><div className="empty-orb"><FolderOpen size={22}/></div><h3>No saved projects yet</h3><p>Choose <b>Save project</b> after selecting audio to keep a local copy you can reopen later.</p></div>:<div className="project-list">{projectList.map(project=><article className="project-card" key={project.id}><div className="project-card-icon"><FileAudio2 size={18}/></div><div className="project-card-info"><strong>{project.name}</strong><span title={project.fileName}>{project.fileName}</span><small>{new Date(project.savedAt).toLocaleString()} <i/> {project.segments.length} transcript segments</small></div><button className="button-secondary project-open" onClick={()=>activateProject(project)} disabled={running||busy||modelLoading}><FolderOpen size={14}/> Open</button><button className="icon-button delete-project" onClick={()=>{setProjectError('');setDeleteTarget(project)}} aria-label={`Delete saved project ${project.name}`} title="Delete project"><Trash2 size={16}/></button></article>)}</div>}
      <div className="dialog-actions library-actions"><span className="storage-location"><HardDrive size={14}/> Browser storage on this Mac</span><button type="button" className="button-secondary" onClick={()=>setLibraryOpen(false)}>Close</button></div>
    </Modal>
    <Modal open={Boolean(pendingOpen)} title="Replace the current workspace?" onClose={()=>setPendingOpen(null)}>
      <p className="dialog-copy">There are unsaved changes in the current workspace. Opening “{pendingOpen?.name}” will replace them. Choose Keep working if you want to save the current work first.{recordingWarning}</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setPendingOpen(null)}>Keep working</button><button className="button-danger" onClick={()=>pendingOpen&&void restoreProject(pendingOpen)}>Discard and open</button></div>
    </Modal>
    <Modal open={Boolean(pendingFile)} title="Replace the current workspace?" onClose={()=>setPendingFile(null)}>
      <p className="dialog-copy">Unsaved transcript edits and settings will be discarded when you replace this audio with “{pendingFile?.name}”. Cancel and save a project first if you want to keep them.{pendingFile&&pendingFile===heldRecording?' Cancelling also keeps the recording.':''}{recordingWarning}</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setPendingFile(null)}>Keep current audio</button><button className="button-danger" onClick={()=>pendingFile&&applyFile(pendingFile)}>Discard changes and replace audio</button></div>
    </Modal>
    <Modal open={removeConfirm} title="Remove this audio?" onClose={()=>setRemoveConfirm(false)}>
      <p className="dialog-copy">This removes the current audio and discards unsaved transcript edits and settings from the workspace. Any saved project remains in the local library.{recordingWarning}</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setRemoveConfirm(false)}>Keep working</button><button className="button-danger" onClick={removeCurrentFile}>Discard changes and remove audio</button></div>
    </Modal>
    <Modal open={draftConfirm} title="Replace the current workspace?" onClose={()=>setDraftConfirm(false)}>
      <p className="dialog-copy">Restoring the recovered edits replaces the audio, unsaved edits and settings in the workspace now. Save a project first if you want to keep them.{recordingWarning}</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setDraftConfirm(false)}>Keep working</button><button className="button-danger" onClick={()=>void restoreDraft()}>Discard and restore</button></div>
    </Modal>
    <Modal open={rerunConfirm} title="Run transcription again?" onClose={()=>setRerunConfirm(false)}>
      <p className="dialog-copy">A new run replaces the current transcript and any edits in this workspace. The last saved project version stays unchanged. Save the current work first if you want to keep it.</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setRerunConfirm(false)}>Keep current transcript</button><button className="button-danger" onClick={()=>{setRerunConfirm(false);void performTranscribe(rerunLanguage)}}>Discard edits and run again</button></div>
    </Modal>
    <Modal open={Boolean(deleteTarget)} title="Delete saved project?" onClose={()=>setDeleteTarget(null)}>
      <p className="dialog-copy">“{deleteTarget?.name}” and its saved audio, transcript, and settings will be removed from this browser. This cannot be undone. If this project is open, the current workspace copy will stay open.</p>
      <div className="dialog-actions"><button className="button-secondary" onClick={()=>setDeleteTarget(null)}>Cancel</button><button className="button-danger" onClick={()=>void confirmDeleteProject()}><Trash2 size={14}/> Delete project</button></div>
    </Modal>
  </div>
}
