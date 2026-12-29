import { Copy, HardDrive, LoaderCircle, RefreshCw, Trash2, X } from 'lucide-react'
import { AiModes, type AiProvider, type AiProviderId, type AiSupport } from '@/components/AiModes'
import { AudioPlayer } from '@/components/AudioPlayer'
import { ExportMenu } from '@/components/ExportMenu'
import { FolderEditor } from '@/components/Folders'
import { RunProgress } from '@/components/RunProgress'
import { TagEditor } from '@/components/TagEditor'
import { TranscriptEditor } from '@/components/TranscriptEditor'
import { TranscriptEmpty } from '@/components/TranscriptEmpty'
import { Translation } from '@/components/Translation'
import { TranscriptWarnings } from '@/components/TranscriptWarnings'
import { api } from '@/lib/api'
import { ignoredControlsMessage } from '@/lib/ignoredControls'
import { isActive, prettyError } from '@/lib/jobs'
import { languageName } from '@/lib/languages'
import { toTxt } from '@/lib/transcriptExport'
import { useElapsed } from '@/lib/useElapsed'
import type { Ai } from '@/lib/useAi'
import type { Documents } from '@/lib/useDocuments'
import type { History } from '@/lib/useHistory'
import type { useMessages } from '@/lib/useMessages'
import type { usePlayer } from '@/lib/usePlayer'
import type { RunControl } from '@/lib/useRunControl'
import type { TranscriptSearch } from '@/lib/useTranscriptSearch'
import type { SaveState } from '@/lib/useTranscript'

const SAVE_TEXT: Record<SaveState, string> = {
  clean: 'Saved to History on this Mac', saved: 'Edits saved to History on this Mac', pending: 'Saving edits…', saving: 'Saving edits…',
  failed: 'Unsaved edits · Session only until you save', conflict: 'Unsaved edits · Changed in another window', gone: 'Session only · No longer in History',
}
const baseLanguage = (code: string) => code.toLowerCase().split(/[-_]/)[0]

type Props = {
  docs: Documents; messages: ReturnType<typeof useMessages>; control: RunControl; history: History; ai: Ai; aiSupport: AiSupport
  aiProvider: AiProvider; onAiProvider: (id: AiProviderId) => void
  search: TranscriptSearch; player: ReturnType<typeof usePlayer>; savedPlayer: ReturnType<typeof usePlayer>; selectedId: string | null
  workspaceFilename?: string; isProcessing: boolean; locked: boolean; hasFile: boolean; defaultLanguage: string; hintedLanguage: boolean
  thenFocus: (from: Element, to: string) => void
  translationLanguages: Record<string, string>
  onRerun: () => void
}

export function TranscriptPanel(props: Props) {
  const { docs, messages: { error, setError, flash }, control, history, ai, search, player, savedPlayer, workspaceFilename, defaultLanguage } = props
  const { job, viewed, historyOpen, shownJob, panelSegments, panelNames, projectId, projectDirty, transcript, naming, done, running } = docs
  const viewedName = viewed?.filename || ''
  const viewedEditable = /^(completed|cancelled)$/.test(String(viewed?.status ?? ''))
  const panelFilename = historyOpen ? viewedName : workspaceFilename
  const panelRunning = !historyOpen && running
  const diarizationReport = (shownJob?.info as { diarization?: { status?: string; reason?: string; recognised?: Record<string, string> } } | null | undefined)?.diarization
  const damage = (shownJob?.info as { audio_damaged?: unknown } | null | undefined)?.audio_damaged, audioDamaged = typeof damage === 'string' ? damage : ''
  const detectedLanguage = (job?.info as { language?: unknown } | null | undefined)?.language
  const detectedCode = typeof detectedLanguage === 'string' ? detectedLanguage : ''
  const languageMismatch = !historyOpen && done && control.runLanguage === 'auto' && job?.task !== 'translate' && props.hintedLanguage
    && defaultLanguage !== 'auto' && Boolean(detectedCode) && baseLanguage(detectedCode) !== baseLanguage(defaultLanguage)
  const fixes = (shownJob?.info as { vocabulary_fixes?: unknown } | null | undefined)?.vocabulary_fixes
  const ignoredNotice = ignoredControlsMessage(shownJob?.ignored_controls)
  const viewedActive = historyOpen && isActive(viewed?.status)
  const viewedElapsed = useElapsed(Boolean(viewedActive))
  const viewedProgress = typeof viewed?.progress === 'number' ? Math.round(viewed.progress) : null
  const cancelViewed = async () => {
    if (!viewed) return
    try { await api(`/api/jobs/${encodeURIComponent(viewed.id)}/cancel`, { method: 'POST' }) } catch (e) { setError(prettyError(e)) }
  }
  const storageText = historyOpen || (job?.id && !projectId) ? SAVE_TEXT[transcript.saveState]
    : projectId ? (projectDirty ? 'Unsaved edits · saved copy unchanged' : 'Saved in this browser') : 'Session only until you save'
  const copy = async () => {
    try { await navigator.clipboard.writeText(toTxt(panelSegments, panelNames)); flash('Transcript copied to clipboard.') }
    catch { setError('Clipboard access was blocked by the browser.') }
  }

  return <section className="panel transcript-panel" aria-labelledby="transcript-heading">
    <div className="transcript-head">
      <div className="transcript-title">
        <h2 id="transcript-heading">{historyOpen ? 'Saved transcript' : 'Transcript'}</h2>
        {panelSegments.length>0&&<span className="segment-count">{panelSegments.length} {panelSegments.length===1?'segment':'segments'}</span>}
        {shownJob?.task==='translate'&&<span className="segment-count">Translated to English</span>}
      </div>
      <div className="output-actions">
        <button className="icon-button" disabled={!panelSegments.length} onClick={copy} title="Copy transcript" aria-label="Copy transcript"><Copy size={16}/></button>
        <ExportMenu cancelled={shownJob?.status === 'cancelled'} rows={panelSegments} names={panelNames} filename={panelFilename}
          approximateTimes={Array.isArray((shownJob?.info as { warnings?: { code?: string }[] } | null | undefined)?.warnings) && ((shownJob?.info as { warnings?: { code?: string }[] }).warnings ?? []).some(item => item?.code === 'approximate_times')}
          onError={e=>setError(prettyError(e))}/>
      </div>
    </div>
    {historyOpen&&viewed&&(viewed.has_audio
      ? <div className="saved-audio">
        <AudioPlayer player={savedPlayer} name={viewedName}/>
        <button type="button" className="icon-button" onClick={()=>history.setAudioConfirm(true)} aria-label="Delete the kept audio" title="Delete the kept audio">
          <Trash2 size={16}/>
        </button>
      </div>
      : <div className="history-banner">
        <HardDrive size={14}/><span>{(viewed.info as { imported?: unknown } | null | undefined)?.imported
          ? 'Imported from a file, so there is no audio.'
          : 'The audio was not kept, so there is no playback. Turn on “Keep the audio in History” before a run to keep it.'}</span>
      </div>)}
    {historyOpen&&viewed&&<div className="saved-meta">
      <TagEditor key={viewed.id} jobId={viewed.id} tags={Array.isArray(viewed.tags) ? viewed.tags as string[] : []}
        onSaved={tags=>docs.updateJob(viewed.id, prev=>({ ...prev, tags }))}/>
      <FolderEditor key={`folder-${viewed.id}`} jobId={viewed.id} folder={typeof viewed.folder === 'string' ? viewed.folder : ''}
        onSaved={folder=>docs.updateJob(viewed.id, prev=>({ ...prev, folder }))}/>
      {viewed.has_audio&&<button type="button" className="button-secondary rerun-button" onClick={props.onRerun} disabled={viewedActive}>
        <RefreshCw size={14}/> Transcribe again
      </button>}
    </div>}
    {viewedActive&&viewed&&<div className="progress-card">
      <div className="progress-top">
        <div className="progress-status"><LoaderCircle size={15} className="spin"/><span role="status">{viewed.status==='queued'?'Waiting in queue':viewed.cancel_requested?'Cancelling…':'Transcribing audio'}</span></div>
        {viewedProgress!==null&&viewed.status==='running'&&<strong>{viewedProgress}%</strong>}
      </div>
      <div className="progress-bottom"><span>{viewedElapsed}s elapsed</span></div>
      <div className="progress-actions">
        <button type="button" className="button-secondary" onClick={()=>void cancelViewed()} disabled={Boolean(viewed.cancel_requested)}><X size={13}/> Cancel transcription</button>
      </div>
    </div>}
    {(!historyOpen||viewed)&&<AiModes support={props.aiSupport} provider={props.aiProvider} onProvider={props.onAiProvider} ready={ai.ready} empty={ai.empty} mode={ai.mode} result={ai.result} stale={ai.stale} pending={ai.pending}
      error={ai.error} saved={shownJob?.ai_results?.filter(item=>item.mode!=='translation').map(item=>item.mode)} onSelect={ai.select} onRun={ai.run} onCancel={ai.cancel} onCopy={ai.copy}
      onSeek={player.src?player.playAt:undefined} onUseName={ai.useSuggestedName} namedLabels={panelNames}/>}
    {ai.ready&&shownJob&&<Translation key={`translation-${shownJob.id}`} job={shownJob} rows={panelSegments} names={panelNames} languages={props.translationLanguages}
      support={props.aiSupport} filename={panelFilename} docs={docs} beforeSend={history.beforeRead} providerLabel={props.aiProvider.label}/>}
    {!panelRunning&&(diarizationReport?.status==='failed'||(diarizationReport?.status==='completed'&&diarizationReport.reason))&&<div className="speaker-failure">
      <strong>Speaker labels could not be produced.</strong><span>{diarizationReport.reason || 'No reason was given.'}</span><span>The transcript is still usable.</span>
    </div>}
    {!panelRunning&&audioDamaged&&<div className="speaker-failure" role="note"><strong>Some of this recording could not be read.</strong><span>{audioDamaged}</span></div>}
    {!panelRunning&&!viewedActive&&<TranscriptWarnings info={shownJob?.info}/>}
    {ignoredNotice&&<p className="field-hint ignored-controls-note" role="status">{ignoredNotice}</p>}
    {!historyOpen&&done&&control.runLanguage==='auto'&&detectedCode&&<p className="field-hint detected-language">Detected: {languageName(detectedCode)}</p>}
    {languageMismatch&&<div className="language-note">
      <span>{`Auto-detect chose ${languageName(detectedCode)}, but your default is ${languageName(defaultLanguage)}. Check the transcript, or re-run in ${languageName(defaultLanguage)}.`}</span>
      <button className="button-secondary" onClick={()=>control.transcribe(defaultLanguage)} disabled={props.locked||!props.hasFile}>
        Re-run in {languageName(defaultLanguage)}
      </button>
    </div>}
    {panelRunning&&<RunProgress control={control} filename={workspaceFilename} names={docs.speakerNames} cancelRequested={Boolean(job?.cancel_requested)}
      thenFocus={props.thenFocus}/>}
    {!panelSegments.length
      ? <div className="transcript-empty"><TranscriptEmpty historyOpen={historyOpen} job={job} viewed={viewed} running={panelRunning} done={done} error={error}/></div>
      : <TranscriptEditor key={shownJob?.id ?? (projectId || 'workspace')} transcript={transcript} filtered={search.filtered} query={search.query}
        onQuery={search.setQuery} searchRef={search.searchRef} names={panelNames} namesUnsaved={naming.unsaved} voiceJobId={diarizationReport?.status==='completed'?shownJob?.id:undefined} recognisedNames={diarizationReport?.recognised} onRename={ai.renameSpeaker} player={player}
        editable={historyOpen?viewedEditable:!props.isProcessing} busy={panelRunning||viewedActive} selectedId={props.selectedId} storageText={storageText}
        vocabularyFixes={typeof fixes==='number'?fixes:undefined} onReload={()=>void history.reloadTranscript()} onRestore={transcript.editedAt?()=>history.setRestoreConfirm(true):undefined}/>}
  </section>
}
