import { Trash2 } from 'lucide-react'
import { Modal } from '@/components/Modal'
import type { History } from '@/lib/useHistory'

/** Confirmations for restoring the original transcript and deleting kept audio. */
export function TranscriptDialogs({ history, viewedName }: { history: History; viewedName: string }) {
  const { restoreConfirm, setRestoreConfirm, audioConfirm, setAudioConfirm } = history
  return <>
    <Modal open={restoreConfirm} title="Restore the original transcript?" onClose={()=>setRestoreConfirm(false)}>
      <p className="dialog-copy">Every edit to this transcript is removed and the engine’s first version comes back. Speaker names and AI results stay. This cannot be undone.</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setRestoreConfirm(false)}>Keep my edits</button>
        <button className="button-danger" onClick={()=>void history.restoreOriginal()}>Restore the original</button>
      </div>
    </Modal>
    <Modal open={audioConfirm} title="Delete the kept audio?" onClose={()=>setAudioConfirm(false)}>
      <p className="dialog-copy">The stored copy of “{viewedName}” is removed from this Mac. The transcript stays. This cannot be undone.</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setAudioConfirm(false)}>Cancel</button>
        <button className="button-danger" onClick={()=>void history.deleteAudio()}><Trash2 size={14}/> Delete audio</button>
      </div>
    </Modal>
  </>
}
