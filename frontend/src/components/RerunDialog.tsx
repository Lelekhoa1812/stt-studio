import { useEffect, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { LanguageOptions, ModelOptions } from '@/components/ConfigPanel'
import { Modal } from '@/components/Modal'
import { api } from '@/lib/api'
import { readableError } from '@/lib/errors'
import { modelChoice } from '@/lib/modelChoice'
import type { Job } from '@/lib/jobs'
import type { Engine } from '@/lib/useEngine'
import type { RunOptions } from '@/lib/useRunSettings'

type Props = { open: boolean; job: Job | null; options: RunOptions; engine: Engine; onClose: () => void; onStarted: (id: string) => void }

const text = (value: unknown) => typeof value === 'string' ? value : ''

/** Transcribes a kept recording again as a new job. */
export function RerunDialog({ open, job, options, engine, onClose, onStarted }: Props) {
  const [model, setModel] = useState(''), [language, setLanguage] = useState('auto'), [translate, setTranslate] = useState(false)
  const [sending, setSending] = useState(false), [error, setError] = useState('')
  const jobId = job?.id ?? '', name = job?.filename || 'Untitled audio', original = text(job?.model)
  // The fields exist only while the dialog is open, so the Workspace's own labels stay the only ones on the page.
  // Each opening starts from what the first transcription used.
  useEffect(() => {
    if (open) { setModel(original || options.settings.model); setLanguage(text(job?.language) || 'auto'); setTranslate(job?.task === 'translate'); setError(''); setSending(false) }
  }, [open])
  const models = !original || engine.models.some(item => item.id === original) ? engine.models : [...engine.models, { id: original, name: original }]
  const settings = { ...options.settings, model: model || options.settings.model }
  const choice = modelChoice({ ...options, settings, translate }, engine)
  const autoOnly = choice.caps.languageHint === 'auto'
  const picked = engine.models.find(item => item.id === settings.model)
  const needsDownload = Boolean(picked && !picked.cached && !choice.modelIsLoaded)
  const start = async () => {
    setSending(true); setError('')
    // Only what this dialog shows is sent; the engine takes every other setting from the first transcription.
    const body = new FormData()
    body.append('model', settings.model)
    body.append('language', autoOnly ? 'auto' : language)
    body.append('task', translate && choice.caps.translation ? 'translate' : 'transcribe')
    if (options.markUnsure && choice.canMarkUnsure) body.append('mark_unsure', 'true')
    try {
      const reply = await api<{ id: string }>(`/api/jobs/${encodeURIComponent(jobId)}/rerun`, { method: 'POST', body })
      onStarted(reply.id)
    } catch (e) { setError(readableError(e)); setSending(false) }
  }
  return <Modal open={open} title="Transcribe again" onClose={() => { if (!sending) onClose() }}>
    {open && <><p className="dialog-copy">The kept audio of “{name}” is transcribed as a new entry in History. This transcript stays as it is.</p>
    <div className="rerun-fields">
      <label className="field"><span className="field-label">Model</span><span className="select-wrap"><select data-autofocus value={settings.model} disabled={sending} onChange={e => setModel(e.target.value)}><ModelOptions models={models}/></select><ChevronDown size={15}/></span></label>
      <label className="field"><span className="field-label">Language</span><span className="select-wrap"><select value={autoOnly ? 'auto' : language} disabled={sending || autoOnly} onChange={e => setLanguage(e.target.value)}><LanguageOptions languages={engine.languages}/></select><ChevronDown size={15}/></span></label>
      {choice.caps.translation && <label className="check-label"><input type="checkbox" checked={translate} disabled={sending} onChange={e => setTranslate(e.target.checked)}/><span>Translate to English</span></label>}
    </div>
    {needsDownload && <p className="field-hint first-download-note">First use downloads this model ({picked!.size ?? 'size unknown'}) from Hugging Face.</p>}
    <p className="field-hint">Speaker labels, beam size and silence skipping stay as they were the first time, and so does the compute type if you keep the model. Words to check follows the Workspace. A one-off vocabulary hint is not reused; your saved vocabulary still applies.</p>
    {error && <div className="dialog-error" role="alert">{error}</div>}
    <div className="dialog-actions">
      <button className="button-secondary" onClick={onClose} disabled={sending}>Cancel</button>
      <button className="button-primary" onClick={() => void start()} disabled={sending}>{sending ? 'Starting…' : 'Start transcription'}</button>
    </div></>}
  </Modal>
}
