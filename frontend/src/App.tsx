import { type ChangeEvent, useRef, useState } from 'react'
import { Keyboard, ShieldCheck } from 'lucide-react'
import type { AiSupport } from '@/components/AiModes'
import { BatchPanel } from '@/components/BatchPanel'
import { ConfigPanel } from '@/components/ConfigPanel'
import { HistoryPanel } from '@/components/HistoryPanel'
import { ApiTokenPanel } from '@/components/ApiTokenPanel'
import { Messages } from '@/components/Messages'
import { TokenGate } from '@/components/TokenGate'
import { ModelStorage } from '@/components/ModelStorage'
import { DeleteProjectDialog, ProjectDialogs } from '@/components/ProjectDialogs'
import { RerunDialog } from '@/components/RerunDialog'
import { RunDock } from '@/components/RunDock'
import { ShortcutsDialog } from '@/components/ShortcutsDialog'
import { Sidebar } from '@/components/Sidebar'
import { SourcePanel } from '@/components/SourcePanel'
import { Topbar } from '@/components/Topbar'
import { TranscriptDialogs } from '@/components/TranscriptDialogs'
import { TranscriptPanel } from '@/components/TranscriptPanel'
import { KnownSpeakers } from '@/components/KnownSpeakers'
import { VocabularyPanel } from '@/components/VocabularyPanel'
import { WorkspaceDialogs } from '@/components/WorkspaceDialogs'
import { api } from '@/lib/api'
import { useApiLocked } from '@/lib/authGate'
import { DialogsHeld } from '@/components/Modal'
import { audioPath, prettyError, type Job } from '@/lib/jobs'
import { modelChoice } from '@/lib/modelChoice'
import { PROJECT_FILE_EXTENSION } from '@/lib/projectFile'
import { useActiveSegment } from '@/lib/useActiveSegment'
import { useAi } from '@/lib/useAi'
import { useDocuments } from '@/lib/useDocuments'
import { useDraftRecovery } from '@/lib/useDraftRecovery'
import { useEngine } from '@/lib/useEngine'
import { useFollowJob } from '@/lib/useFollowJob'
import { useHistory } from '@/lib/useHistory'
import { useMessages } from '@/lib/useMessages'
import { usePlayer } from '@/lib/usePlayer'
import { useProjectLibrary } from '@/lib/useProjectLibrary'
import { useRefocus } from '@/lib/useRefocus'
import { useRunControl } from '@/lib/useRunControl'
import { useRunSettings } from '@/lib/useRunSettings'
import { useRunState } from '@/lib/useRunState'
import { useShowTranscript } from '@/lib/useShowTranscript'
import { useShortcuts } from '@/lib/useShortcuts'
import { useSourceFile } from '@/lib/useSourceFile'
import { useTranscriptSearch } from '@/lib/useTranscriptSearch'

export default function App() {
  const importRef = useRef<HTMLInputElement>(null)
  // The hooks run their effects in the order they are called here.
  const messages = useMessages()
  const [apiLocked, unlockApi] = useApiLocked()
  const docs = useDocuments()
  const options = useRunSettings(docs.setProjectDirty)
  const engine = useEngine(options, messages.setError)
  const { job, viewed, historyOpen, done, running, segments } = docs
  const run = useRunState(running)
  const { isProcessing } = run
  const source = useSourceFile({ docs, messages, isProcessing, mediaCaps: engine.mediaCaps })
  const { file, locked, audioUrl } = source
  const ai = useAi(docs, messages)
  // Audio for the workspace is the chosen file. After a reload it can only come from the copy kept with the job.
  const workspacePlayer = usePlayer(audioUrl || (done && job?.has_audio ? audioPath(job.id) : ''))
  const savedPlayer = usePlayer(historyOpen && viewed?.has_audio ? audioPath(viewed.id) : '')
  const player = historyOpen ? savedPlayer : workspacePlayer
  const search = useTranscriptSearch(docs.panelSegments, historyOpen, docs.shownJob?.id, docs.transcript.version)
  const selection = useActiveSegment()
  const thenFocus = useRefocus()
  const choice = modelChoice(options, engine)
  const control = useRunControl({ docs, messages, run, source, options, engine, choice })
  const projects = useProjectLibrary({ docs, messages, run, source, options, engine, duration: workspacePlayer.duration })
  const recovery = useDraftRecovery({ docs, messages, source, health: engine.health, restoreProject: projects.restoreProject })
  const history = useHistory({
    docs, messages, projectList: projects.projectList, pauseWorkspace: workspacePlayer.pause,
    resetView: () => { search.setQuery(''); selection.setActiveSegmentId(null) },
  })
  const [helpOpen, setHelpOpen] = useState(false), [rerunOpen, setRerunOpen] = useState(false), [reloadKey, setReloadKey] = useState(0)
  useShortcuts({ docs, search, selection, player, control, onHelp: () => setHelpOpen(true), disabled: apiLocked })
  useShowTranscript(running && !historyOpen, historyOpen ? viewed?.id : undefined)
  const { follow, followed } = useFollowJob(docs, messages, () => void engine.refresh())
  const historyRef = useRef(history)
  historyRef.current = history
  // The re-run is a new job: list it, open it and follow it. The old transcript stays.
  const rerunStarted = async (id: string) => {
    setRerunOpen(false); setReloadKey(key => key + 1); follow(id); void engine.refresh()
    try {
      await historyRef.current.beforeRead()
      historyRef.current.openHistoryJob(await api<Record<string, unknown>>(`/api/jobs/${encodeURIComponent(id)}`))
    } catch (e) { messages.setError(`The new transcription started, but it could not be opened: ${prettyError(e)}`) }
  }
  // An age limit removed recordings, so the transcripts on screen may have lost their audio.
  const recheckAudio = () => {
    for (const id of new Set([docs.job?.id, viewed?.id])) if (id) {
      void api<Job>(`/api/jobs/${encodeURIComponent(id)}`).then(found => docs.updateJob(id, prev => ({ ...prev, has_audio: Boolean(found.has_audio) }))).catch(() => {})
    }
  }

  const { settings, translate, keepAudio, labelSpeakers, setLabelSpeakers, markUnsure, setMarkUnsure, batched, setBatched } = options
  const { health, models, mediaCaps, refresh } = engine
  const { selectedRuntime, caps, effectiveSpeakerSupport, effectiveCompute, task, modelIsLoaded, canMarkUnsure } = choice
  const effectiveAiSupport: AiSupport = !historyOpen && docs.workspace.saveState === 'gone'
    ? { checked: true, available: false, reason: 'This transcript is no longer in History, so AI modes cannot run on it.' }
    : docs.draftOnlyJob && !historyOpen ? { checked: true, available: false, reason: 'AI runs on a saved job. Open it from History.' } : engine.aiSupport
  const workspaceFilename = file?.name ?? job?.filename ?? undefined
  const pickedModel = models.find(item => item.id === settings.model)
  const captionSettings = {
    model: settings.model, modelName: pickedModel?.name ?? settings.model, runtime: selectedRuntime, compute: effectiveCompute,
    language: caps.languageHint === 'auto' ? 'auto' : settings.language, needsDownload: Boolean(pickedModel && !pickedModel.cached && !modelIsLoaded),
  }
  const alerts = <Messages error={messages.error} notice={messages.notice} status={control.spokenStatus || control.spokenEnd}
    onDismiss={()=>messages.setError('')}/>
  const recordingWarning = source.unsavedRecording ? ' The recording in the workspace is not saved anywhere else and will be lost.' : ''
  const batchSettings = {
    model: settings.model, runtime: selectedRuntime, compute: effectiveCompute, language: caps.languageHint === 'auto' ? 'auto' : settings.language,
    translate: task === 'translate', keepAudio, batched: batched && selectedRuntime === 'faster-whisper', markUnsure: markUnsure && canMarkUnsure, ...(caps.beamSize ? { beam: settings.beam } : {}), ...(caps.vad ? { vad: settings.vad } : {}),
    ...(caps.initialPrompt ? { prompt: settings.prompt } : {}),
  }

  // Work that exists nowhere else: a recording in progress or not yet saved, or a transcription still running.
  const unsavedWork = () => source.locked || Boolean(source.heldRecording) || source.workspaceAtRisk()
  // While the token is missing the app stays mounted but hidden, so a recording in progress keeps running. Every panel would only be refused until the token is pasted.
  // Reloading would discard unsaved audio, so the page reloads only when there is none; otherwise the app is unlocked in place.
  const onTokenConnected = () => {
    if (unsavedWork()) { unlockApi(); void engine.refresh(); return }
    window.location.reload()
  }

  return <>
  {apiLocked && <TokenGate onConnected={onTokenConnected}/>}
  <DialogsHeld.Provider value={apiLocked}>
  <div className="app-shell" hidden={apiLocked}>
    <Sidebar historyOpen={historyOpen} onView={history.showView} health={health} onReconnect={refresh}/>
    <main className="main-area">
      <Topbar docs={docs} projects={projects} workspaceFilename={workspaceFilename} hasFile={Boolean(file)} locked={locked}
        onImport={()=>importRef.current?.click()}/>
      <div className="workspace-content">
        <div className="page-heading">
          <h1>{historyOpen ? 'History' : 'Transcription workspace'}</h1>
          <p className="page-subtitle">{historyOpen
            ? 'Transcripts stay on this Mac until you delete them. Search, edit and export them here.'
            : 'Accurate speech recognition, entirely on your device.'}</p>
        </div>
        <div className="work-grid">
          <section className="left-column" hidden={historyOpen} aria-label="Audio and settings">
            <SourcePanel source={source} isProcessing={isProcessing} mediaCaps={mediaCaps} player={workspacePlayer} filename={workspaceFilename}
              segments={segments} captions={captionSettings} onError={messages.setError} thenFocus={thenFocus}/>
            <ConfigPanel settings={settings} onChange={options.changeSettings} models={models} computeTypes={engine.computeTypes} languages={engine.languages}
              beamMax={engine.beamMax} languageHint={options.languageHint} onLanguage={options.changeLanguage} defaultLanguage={options.defaultLanguage} translate={translate}
              onTranslate={options.changeTranslate} keepAudio={keepAudio} onKeepAudio={options.setKeepAudio}
              markUnsure={markUnsure} canMarkUnsure={canMarkUnsure} onMarkUnsure={setMarkUnsure}
              batched={batched} canBatch={selectedRuntime === 'faster-whisper'} onBatched={setBatched} labelSpeakers={labelSpeakers}
              speakerSupport={effectiveSpeakerSupport} onLabelSpeakers={setLabelSpeakers} onAddModel={engine.addCustomModel} disabled={locked}
              offline={health==='offline'} loaded={modelIsLoaded} loading={run.modelLoading} onLoad={()=>void control.loadModel()}/>
            <RunDock messages={!historyOpen&&alerts} pollingPaused={run.pollingPaused} busy={run.busy} engineBusy={engine.engineBusy} locked={locked}
              hasFile={Boolean(file)} onRun={control.pressRunButton}/>
            {engine.engineBusy&&<p className="field-hint engine-busy-note">The local engine is at its job limit. Wait for a transcription to finish.</p>}
            {run.batchRunning&&<p className="field-hint batch-running-note">A batch is running. Wait for it to finish, or cancel it in the batch queue, before transcribing a single file.</p>}
            {recovery.draft&&<div className="alert success-alert" role="status">
              <div><strong>Recovered unsaved edits</strong><span>Restore them to keep working, or discard this draft.</span></div>
              <button className="button-secondary" onClick={recovery.requestRestoreDraft} disabled={locked} title={locked?'Wait for the current work to finish.':undefined}>
                Restore
              </button>
              <button className="button-secondary" onClick={recovery.discardDraft}>Discard</button>
            </div>}
            {engine.modelsError&&health==='online'&&<p className="subtle-error">Model list unavailable. Showing common models.</p>}
          </section>
          {historyOpen && <HistoryPanel online={health !== 'offline'} activeId={viewed?.id} activeHasAudio={viewed?.has_audio} beforeRead={history.beforeRead}
            activeTags={viewed?.tags as string[] | undefined} activeFolder={viewed?.folder as string | null | undefined}
            onFiled={(id, folder) => docs.updateJob(id, prev => ({ ...prev, folder }))} followed={followed} reloadKey={reloadKey} onRecordingsDeleted={recheckAudio}
            messages={alerts} onOpen={history.openHistoryJob} onDeleted={history.forgetDeletedJob}/>}
          <TranscriptPanel docs={docs} messages={messages} control={control} history={history} ai={ai} aiSupport={effectiveAiSupport} aiProvider={engine.aiProvider} onAiProvider={engine.changeAiProvider} search={search}
            player={player} savedPlayer={savedPlayer} selectedId={selection.activeSegmentId} workspaceFilename={workspaceFilename}
            isProcessing={isProcessing} locked={locked} hasFile={Boolean(file)} defaultLanguage={options.defaultLanguage}
            hintedLanguage={caps.languageHint !== 'auto'} translationLanguages={engine.translationLanguages} thenFocus={thenFocus} onRerun={()=>setRerunOpen(true)}/>
          {/* After the transcript, so a narrow window reaches it sooner. A wide one puts these back under the settings. */}
          <section className="extra-column" hidden={historyOpen} aria-label="Vocabulary and models">
            <VocabularyPanel online={health !== 'offline'} termsUsed={Boolean(caps.initialPrompt)}/>
            <KnownSpeakers online={health !== 'offline'}/>
            <ModelStorage models={models} online={health !== 'offline'} busy={locked} onChanged={() => void refresh()}/>
            <ApiTokenPanel online={health !== 'offline'}/>
          </section>
        </div>
        <div hidden={historyOpen}>
          <BatchPanel visible={!historyOpen} beforeRead={history.beforeRead} settings={batchSettings} online={health==='online'} disabled={locked}
            speakerSupport={effectiveSpeakerSupport} labelSpeakers={labelSpeakers} onLabelSpeakersChange={setLabelSpeakers}
            onRunningChange={run.setBatchRunning} mediaCaps={mediaCaps} maxBatchFiles={engine.maxBatchFiles}/>
        </div>
        <footer className="app-footer"><span><ShieldCheck size={14}/> Audio stays on this Mac unless you pick a hosted model</span><button type="button" className="icon-button icon-only shortcuts-button" onClick={()=>setHelpOpen(true)} aria-label="Keyboard shortcuts" title="Keyboard shortcuts (press ?)"><Keyboard size={15}/></button><span>STT Studio</span></footer>
      </div>
    </main>
    <input ref={importRef} type="file" accept={PROJECT_FILE_EXTENSION} hidden aria-label="Project file to import"
      onChange={(e:ChangeEvent<HTMLInputElement>)=>{const picked=e.target.files?.[0]; e.target.value=''; if (picked) void projects.importProjectFile(picked)}}/>
    <TranscriptDialogs history={history} viewedName={viewed?.filename || ''}/>
    <ProjectDialogs projects={projects} projectId={docs.projectId} projectName={docs.projectName} opening={running||run.busy||run.modelLoading}
      recordingWarning={recordingWarning}/>
    <WorkspaceDialogs source={source} recovery={recovery} control={control} recordingWarning={recordingWarning}/>
    <DeleteProjectDialog projects={projects}/>
    <RerunDialog open={rerunOpen} job={viewed} options={options} engine={engine}
      onClose={()=>setRerunOpen(false)} onStarted={id=>void rerunStarted(id)}/>
    <ShortcutsDialog open={helpOpen} onClose={()=>setHelpOpen(false)}/>
  </div>
  </DialogsHeld.Provider>
</>
}
