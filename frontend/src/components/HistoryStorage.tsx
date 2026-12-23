import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { ChevronDown, Download, LoaderCircle, Upload } from 'lucide-react'
import { Modal } from '@/components/Modal'
import { api, responseError, saveBlob, sendJson } from '@/lib/api'
import { readableError } from '@/lib/errors'

const CHOICES = [7, 30, 90, 365]
const count = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

type Restored = { restored: number; already_present: number; recordings: number }

/** How long kept recordings last, and backing History up or bringing it back. */
export function HistoryStorage({ onRecordingsDeleted, onRestored }: { onRecordingsDeleted: () => void; onRestored: () => void }) {
  // undefined until the engine has said what is set, so the list never claims "Never" by guessing.
  const [days, setDays] = useState<number | null>()
  const [pending, setPending] = useState<{ days: number; wouldDelete: number } | null>(null)
  const [busy, setBusy] = useState<'' | 'limit' | 'backup' | 'restore'>('')
  const [message, setMessage] = useState(''), [error, setError] = useState(''), [withAudio, setWithAudio] = useState(false)
  const picker = useRef<HTMLInputElement>(null)

  const load = async () => {
    try { setDays((await api<{ audio_retention_days: number | null }>('/api/settings')).audio_retention_days ?? null) }
    catch { setDays(undefined) }
  }
  useEffect(() => { void load() }, [])

  const run = async (kind: typeof busy, action: () => Promise<void>) => {
    setBusy(kind); setMessage(''); setError('')
    try { await action() } catch (e) { setError(readableError(e)) } finally { setBusy('') }
  }
  const saveLimit = (value: number | null) => run('limit', async () => {
    const reply = await api<{ audio_retention_days: number | null; deleted_audio: number }>('/api/settings', sendJson('PUT', { audio_retention_days: value }))
    setPending(null); setDays(reply.audio_retention_days)
    setMessage(value === null ? 'Kept recordings are no longer deleted automatically.'
      : `Saved. ${count(reply.deleted_audio, 'recording')} deleted now. Transcripts stay.`)
    if (reply.deleted_audio) onRecordingsDeleted()
  })
  const choose = (value: string) => {
    if (value === 'never') return void saveLimit(null)
    void run('limit', async () => {
      const preview = await api<{ would_delete: number }>(`/api/settings?preview_days=${value}`)
      setPending({ days: Number(value), wouldDelete: preview.would_delete })
    })
  }
  const backUp = () => run('backup', async () => {
    // No time limit: a backup with recordings can take minutes to write.
    const response = await fetch(`/api/backup${withAudio ? '?include_audio=true' : ''}`)
    if (!response.ok) throw await responseError(response)
    saveBlob(await response.blob(), response.headers.get('content-disposition')?.match(/filename="?([^";]+)/)?.[1] ?? 'stt-studio-backup.zip')
    setMessage('Backup downloaded.')
  })
  const restore = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]; event.target.value = ''
    if (!file) return
    void run('restore', async () => {
      const body = new FormData(); body.append('file', file)
      const reply = await api<Restored>('/api/restore', { method: 'POST', body })
      setMessage(`Restored ${count(reply.restored, 'transcript')} and ${count(reply.recordings, 'recording')}. ${reply.already_present} already here.`)
      onRestored()
    })
  }
  const choices = days && !CHOICES.includes(days) ? [...CHOICES, days].sort((a, b) => a - b) : CHOICES

  return <details className="history-tools">
    <summary><span>Recordings and backup</span><ChevronDown size={14}/></summary>
    <div className="history-tools-body">
      <label className="field"><span className="field-label">Delete kept recordings after</span>
        <span className="select-wrap"><select value={days === undefined ? '' : days ?? 'never'} disabled={days === undefined || Boolean(busy)} onChange={e => choose(e.target.value)}>
          {days === undefined && <option value="">Not available</option>}
          <option value="never">Never</option>
          {choices.map(value => <option key={value} value={value}>{value} days</option>)}
        </select><ChevronDown size={15}/></span>
        <span className="field-hint">Only the audio is deleted. Transcripts stay.</span>
      </label>
      {days === undefined && <button type="button" className="text-button" onClick={() => void load()}>Try reading the setting again</button>}
      <div className="backup-row">
        <button type="button" className="button-secondary" onClick={() => void backUp()} disabled={Boolean(busy)}><Download size={14}/>{busy === 'backup' ? 'Preparing…' : 'Download backup'}</button>
        <label className="check-label"><input type="checkbox" checked={withAudio} onChange={e => setWithAudio(e.target.checked)}/><span>Include kept recordings</span></label>
      </div>
      <div className="backup-row">
        <button type="button" className="button-secondary" onClick={() => picker.current?.click()} disabled={Boolean(busy)}><Upload size={14}/>{busy === 'restore' ? 'Restoring…' : 'Restore a backup'}</button>
        <span className="field-hint">Adds what is in a backup .zip. Nothing here is replaced.</span>
        <input ref={picker} type="file" accept=".zip,application/zip" hidden aria-label="Backup file to restore" onChange={restore}/>
      </div>
      {busy && <p className="field-hint"><LoaderCircle size={12} className="spin"/> Working…</p>}
      <p className="history-tools-result" role="status">{message}</p>
      {error && !pending && <div className="dialog-error" role="alert">{error}</div>}
    </div>
    <Modal open={Boolean(pending)} title="Delete old recordings?" onClose={() => { if (!busy) { setPending(null); setError('') } }}>
      {pending && <p className="dialog-copy">{pending.wouldDelete ? `${count(pending.wouldDelete, 'kept recording')} older than ${pending.days} days will be deleted now.` : `No kept recording is older than ${pending.days} days, so nothing is deleted now.`} From then on, recordings are deleted once they are {pending.days} days old. Transcripts stay. Deleted audio cannot be brought back.</p>}
      {error && <div className="dialog-error" role="alert">{error}</div>}
      <div className="dialog-actions">
        <button className="button-secondary" onClick={() => { setPending(null); setError('') }} disabled={Boolean(busy)}>Cancel</button>
        <button className="button-danger" onClick={() => pending && void saveLimit(pending.days)} disabled={Boolean(busy)}>Set the limit</button>
      </div>
    </Modal>
  </details>
}
