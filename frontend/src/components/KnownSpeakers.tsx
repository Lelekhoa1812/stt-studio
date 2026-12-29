import { useEffect, useState, type FormEvent } from 'react'
import { Check, ChevronDown, LoaderCircle, Trash2, UserRoundCheck, UserRoundX } from 'lucide-react'
import { Modal } from '@/components/Modal'
import { api, sendJson } from '@/lib/api'
import { readableError } from '@/lib/errors'
import { VOICES_CHANGED, voicesChanged, type KnownSpeakers as State } from '@/lib/knownSpeakers'

type Person = State['speakers'][number]
type Pending = { title: string; copy: string; action: string; run: () => Promise<State>; done: string }

/** The opt-in for recognising saved voices, and the list of them. */
export function KnownSpeakers({ online }: { online: boolean }) {
  const [open, setOpen] = useState(false), [state, setState] = useState<State | null>(null)
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('')
  const [pending, setPending] = useState<Pending | null>(null)

  const load = async () => {
    setError('')
    try { setState(await api<State>('/api/known-speakers')) } catch (e) { setError(readableError(e)) }
  }
  useEffect(() => {
    if (!open || !online) return
    void load()
    window.addEventListener(VOICES_CHANGED, load)
    return () => window.removeEventListener(VOICES_CHANGED, load)
  }, [open, online])

  const run = async (action: () => Promise<State>, done: string) => {
    setBusy(true); setError(''); setNotice('')
    try { setState(await action()); setNotice(done); setPending(null); voicesChanged(); return true }
    catch (e) { setError(readableError(e)); return false } finally { setBusy(false) }
  }
  const setEnabled = (enabled: boolean) => () => api<State>('/api/known-speakers/enabled', sendJson('PUT', { enabled }))
  const toggle = (enabled: boolean) => {
    if (enabled) return void run(setEnabled(true), 'On. Voices can be remembered from recordings transcribed from now on.')
    setError('')
    setPending({ title: 'Turn off speaker recognition?', copy: 'Every saved voice and every stored voice fingerprint is deleted. Names already in transcripts stay.',
      action: 'Turn off and delete', run: setEnabled(false), done: 'Off. All voice fingerprints were deleted.' })
  }
  const forget = (person: Person) => {
    setError('')
    setPending({ title: `Forget ${person.name}?`, copy: 'The saved voice and its fingerprints are deleted. Names already in transcripts stay.',
      action: 'Forget voice', run: () => api<State>(`/api/known-speakers/${encodeURIComponent(person.id)}`, { method: 'DELETE' }), done: `Forgot ${person.name}. The fingerprints were deleted.` })
  }
  const forgetAll = () => {
    setError('')
    setPending({ title: 'Forget all voices?', copy: 'Every saved voice and every stored voice fingerprint is deleted. Names already in transcripts stay.',
      action: 'Forget all', run: () => api<State>('/api/known-speakers', { method: 'DELETE' }), done: 'All voice fingerprints were deleted.' })
  }

  return <details className="panel vocabulary-panel" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>
      <span className="step-icon"><UserRoundCheck size={14}/></span>
      <span className="vocabulary-title"><h2>Known speakers</h2><span>Name a voice once.</span></span>
      <ChevronDown size={14}/>
    </summary>
    <div className="vocabulary-body">
      {!online ? <p className="field-hint">Start the local engine to see this setting.</p> : !state
        ? error ? <><div className="dialog-error" role="alert">{error}</div><button type="button" className="button-secondary" onClick={() => void load()}>Try again</button></>
          : <p className="field-hint"><LoaderCircle size={12} className="spin"/> Reading…</p>
        : <>
          <label className="check-label"><input type="checkbox" checked={state.enabled} disabled={busy} onChange={e => toggle(e.target.checked)}/><span>Recognise known speakers</span></label>
          <p className="field-hint">Off unless you turn it on. A voice fingerprint is biometric data. It is stored on this Mac without encryption (FileVault encrypts the disk), and it is left out of backups and exports. Turning this off deletes all of them. Ask people before you save their voice.</p>
          {state.enabled && <section>
            <h3>Saved voices <span>{state.speakers.length}/{state.limit}</span></h3>
            {!state.speakers.length && <p className="field-hint">None yet. Transcribe with “Label speakers”, name a speaker, then choose “Remember this voice”.</p>}
            <ul className="vocabulary-rules">{state.speakers.map(person => <SavedVoice key={person.id} person={person} busy={busy} onForget={() => forget(person)}
              onRename={name => run(() => api<State>(`/api/known-speakers/${encodeURIComponent(person.id)}`, sendJson('PATCH', { name })), `Renamed to ${name}.`)}/>)}</ul>
            {state.speakers.length > 0 && <button type="button" className="button-secondary icon-only" disabled={busy} onClick={forgetAll} aria-label="Forget all voices" title="Forget all voices"><Trash2 size={15}/></button>}
          </section>}
          {error && !pending && <div className="dialog-error" role="alert">{error}</div>}
        </>}
      <p className="history-tools-result" role="status">{notice}</p>
    </div>
    <Modal open={Boolean(pending)} title={pending?.title ?? ''} onClose={() => { if (!busy) { setPending(null); setError('') } }}>
      {pending && <p className="dialog-copy">{pending.copy}</p>}
      {error && <div className="dialog-error" role="alert">{error}</div>}
      <div className="dialog-actions">
        <button type="button" className="button-secondary" data-autofocus disabled={busy} onClick={() => { setPending(null); setError('') }}>Cancel</button>
        <button type="button" className="button-danger" disabled={busy} onClick={() => pending && void run(pending.run, pending.done)}>{pending?.action}</button>
      </div>
    </Modal>
  </details>
}

function SavedVoice({ person, busy, onRename, onForget }: { person: Person; busy: boolean; onRename: (name: string) => Promise<boolean>; onForget: () => void }) {
  const [name, setName] = useState(person.name)
  useEffect(() => setName(person.name), [person.name])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    const next = name.trim()
    if (next && next !== person.name && !busy) void onRename(next)
  }
  return <li>
    <form className="vocabulary-form" onSubmit={submit}>
      <input aria-label={`Saved name ${person.name}`} value={name} maxLength={80} onChange={e => setName(e.target.value)}/>
      <button type="submit" className="button-secondary icon-only" aria-label={`Rename ${person.name}`} title="Save the new name" disabled={!name.trim() || name.trim() === person.name}><Check size={15}/></button>
      <button type="button" className="button-secondary icon-only" aria-label={`Forget ${person.name}`} title="Forget this voice" disabled={busy} onClick={onForget}><UserRoundX size={15}/></button>
    </form>
  </li>
}
