import { Modal } from '@/components/Modal'
import type { DraftRecovery } from '@/lib/useDraftRecovery'
import type { RunControl } from '@/lib/useRunControl'
import type { SourceFile } from '@/lib/useSourceFile'

type Props = { source: SourceFile; recovery: DraftRecovery; control: RunControl; recordingWarning: string }

/** Confirmations before the workspace audio or transcript is replaced or removed. */
export function WorkspaceDialogs({ source, recovery, control, recordingWarning }: Props) {
  const { pendingFile, setPendingFile, heldRecording, removeConfirm, setRemoveConfirm } = source
  const { draftConfirm, setDraftConfirm } = recovery
  const { rerunConfirm, setRerunConfirm } = control
  return <>
    <Modal open={Boolean(pendingFile)} title="Replace the current workspace?" onClose={()=>setPendingFile(null)}>
      <p className="dialog-copy">{source.unsavedRecording
        ? <>The recording in the workspace has not been transcribed or saved, so replacing it with “{pendingFile?.name}” loses it. Keep it and transcribe or save it first if you need it.</>
        : <>Unsaved transcript edits and settings will be discarded when you replace this audio with “{pendingFile?.name}”. Cancel and save a project first if you want to keep them.</>}{pendingFile&&pendingFile===heldRecording?' Cancelling also keeps the new recording.':''}{recordingWarning}</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setPendingFile(null)}>Keep current audio</button>
        <button className="button-danger" onClick={()=>pendingFile&&source.applyFile(pendingFile)}>Discard changes and replace audio</button>
      </div>
    </Modal>
    <Modal open={removeConfirm} title="Remove this audio?" onClose={()=>setRemoveConfirm(false)}>
      <p className="dialog-copy">This removes the current audio and discards unsaved transcript edits and settings from the workspace. Any saved project remains in the local library.{recordingWarning}</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setRemoveConfirm(false)}>Keep working</button>
        <button className="button-danger" onClick={source.removeCurrentFile}>Discard changes and remove audio</button>
      </div>
    </Modal>
    <Modal open={draftConfirm} title="Replace the current workspace?" onClose={()=>setDraftConfirm(false)}>
      <p className="dialog-copy">Restoring the recovered edits replaces the audio, unsaved edits and settings in the workspace now. Save a project first if you want to keep them.{recordingWarning}</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setDraftConfirm(false)}>Keep working</button>
        <button className="button-danger" onClick={()=>void recovery.restoreDraft()}>Discard and restore</button>
      </div>
    </Modal>
    <Modal open={rerunConfirm} title="Run transcription again?" onClose={()=>setRerunConfirm(false)}>
      <p className="dialog-copy">A new run replaces the current transcript and any edits in this workspace. The last saved project version stays unchanged. Save the current work first if you want to keep it.</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setRerunConfirm(false)}>Keep current transcript</button>
        <button className="button-danger" onClick={control.confirmRerun}>Discard edits and run again</button>
      </div>
    </Modal>
  </>
}
