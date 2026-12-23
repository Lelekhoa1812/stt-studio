import { useEffect, useId, useState, type FormEvent } from 'react'
import { Folder } from 'lucide-react'
import { Modal } from '@/components/Modal'
import { api, sendJson } from '@/lib/api'
import { readableError } from '@/lib/errors'
import { FOLDER_HELP, listFolders, type FolderCount } from '@/lib/folders'

const MAX_LENGTH = 304

function Options({ id, folders }: { id: string; folders: FolderCount[] }) {
  return <datalist id={id}>{folders.map(item => <option key={item.folder} value={item.folder}/>)}</datalist>
}

/** Where one saved transcript is filed. Saving an empty box takes it out of its folder. */
export function FolderEditor({ jobId, folder, onSaved }: { jobId: string; folder: string; onSaved: (folder: string | null) => void }) {
  const [draft, setDraft] = useState(folder), [error, setError] = useState(''), [saving, setSaving] = useState(false)
  const [known, setKnown] = useState<FolderCount[]>([])
  const list = useId()
  useEffect(() => { setDraft(folder); setError('') }, [folder])
  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (saving) return
    setSaving(true); setError('')
    try {
      const reply = await api<{ folder: string | null; moved: string[] }>('/api/jobs/folder', sendJson('POST', { ids: [jobId], folder: draft.trim() || null }))
      if (!reply.moved.length) throw new Error('This transcript is no longer saved.')
      onSaved(reply.folder); setDraft(reply.folder ?? '')
    } catch (e) { setError(readableError(e)) } finally { setSaving(false) }
  }
  return <form className="folder-editor" onSubmit={save}>
    <Folder size={14} aria-hidden="true"/>
    <input aria-label="Folder" title={FOLDER_HELP} placeholder="No folder" list={list} value={draft} maxLength={MAX_LENGTH}
      onChange={e => setDraft(e.target.value)} onFocus={() => void listFolders().then(setKnown).catch(() => {})}/>
    <Options id={list} folders={known}/>
    <button type="submit" className="button-secondary" disabled={draft.trim() === folder} aria-disabled={saving}>{folder && !draft.trim() ? 'Remove from folder' : 'Move'}</button>
    {error && <p className="subtle-error" role="alert">{error}</p>}
  </form>
}

type DialogProps = {
  open: boolean; title: string; label: string; action: (value: string) => string; initial: string; required?: boolean
  folders: FolderCount[]; onClose: () => void; onSubmit: (value: string) => Promise<void>
}

/** Asks for a folder name: to move the selected transcripts, or to rename a folder. */
export function FolderDialog({ open, title, label, action, initial, required, folders, onClose, onSubmit }: DialogProps) {
  const [value, setValue] = useState(initial), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const list = useId(), field = useId()
  useEffect(() => { if (open) { setValue(initial); setError('') } }, [open])
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true); setError('')
    try { await onSubmit(value.trim()) } catch (e) { setError(readableError(e)) } finally { setBusy(false) }
  }
  const close = () => { if (!busy) onClose() }
  return <Modal open={open} title={title} onClose={close}>
    <form onSubmit={submit}>
      <label className="dialog-label" htmlFor={field}>{label}</label>
      <input id={field} className="dialog-input" data-autofocus list={list} value={value} maxLength={MAX_LENGTH} onChange={e => setValue(e.target.value)}/>
      <Options id={list} folders={folders}/>
      <p className="dialog-note">{FOLDER_HELP}</p>
      {error && <div className="dialog-error" role="alert">{error}</div>}
      <div className="dialog-actions">
        <button type="button" className="button-secondary" onClick={close} disabled={busy}>Cancel</button>
        <button type="submit" className="button-primary" disabled={busy || (required && !value.trim())}>{action(value.trim())}</button>
      </div>
    </form>
  </Modal>
}
