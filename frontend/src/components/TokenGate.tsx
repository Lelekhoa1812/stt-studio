import { useState, type FormEvent } from 'react'
import { KeyRound } from 'lucide-react'
import { responseError } from '@/lib/api'

// Shown over the app when the local engine refuses this browser. It cannot be dismissed, because nothing works without the token.
// The app stays mounted behind it, so a recording in progress keeps running. `onConnected` decides what happens after the token is accepted.
export function TokenGate({ onConnected }: { onConnected: () => void }) {
  const [token, setToken] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!token.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/session', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: token.trim() }) })
      if (!response.ok) { setError((await responseError(response)).message); return }
      onConnected()
    } catch {
      setError('Could not reach the local engine. Check that STT Studio is running, then try again.')
    } finally {
      setBusy(false)
    }
  }

  return <div className="token-gate">
    <form className="token-card" role="alertdialog" aria-modal="true" aria-labelledby="token-gate-title" aria-describedby="token-gate-body" onSubmit={submit}>
      <h2 id="token-gate-title"><KeyRound size={16}/> Enter the API token</h2>
      <p id="token-gate-body" className="field-hint">The local engine only answers this app once it has the token. Copy it from the launcher terminal (./scripts/start.sh) or from the Settings panel on any page. This browser remembers it until its cookies are cleared.</p>
      <label className="field"><span className="field-label">API token</span>
        <input data-autofocus type="password" autoComplete="off" spellCheck={false} value={token} onChange={e => setToken(e.target.value)} aria-invalid={Boolean(error)} aria-describedby={error ? 'token-gate-error' : undefined}/>
      </label>
      {error && <p id="token-gate-error" className="subtle-error" role="alert">{error}</p>}
      <button type="submit" className="button-primary" disabled={busy || !token.trim()}>{busy ? 'Checking…' : 'Connect'}</button>
    </form>
  </div>
}
