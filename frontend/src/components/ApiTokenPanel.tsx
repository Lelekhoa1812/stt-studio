import { useState } from 'react'
import { Copy, KeyRound } from 'lucide-react'
import { api } from '@/lib/api'

// Settings for the local API token. The CLI, MCP server and folder watcher read the same token from the data folder,
// so this is only needed to paste it into another client or into STT_STUDIO_TOKEN.
export function ApiTokenPanel({ online }: { online: boolean }) {
  const [token, setToken] = useState('')
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)

  const reveal = async () => {
    setError('')
    try {
      setToken((await api<{ token: string }>('/api/session/token')).token)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The token could not be read.')
    }
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(token)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      setError('Copy failed. Select the token and copy it by hand.')
    }
  }

  return <section className="panel api-token-panel" aria-labelledby="api-token-heading">
    <div className="panel-heading"><div className="step-icon"><KeyRound size={13}/></div><div><h2 id="api-token-heading">Settings: local API token</h2></div></div>
    <p className="field-hint">Every request to the local engine needs this token. This browser already has it. Paste it into STT_STUDIO_TOKEN for scripts that run as another user. To change it, stop the engine, delete <code>api-token</code> in the data folder and start again; every browser and script then needs the new token.</p>
    {token
      ? <div className="api-token-value"><code>{token}</code><button type="button" className="button-secondary" onClick={copy}><Copy size={13}/> {copied ? 'Copied' : 'Copy'}</button></div>
      : <button type="button" className="button-secondary" onClick={reveal} disabled={!online}>Show token</button>}
    {error && <p className="subtle-error" role="alert">{error}</p>}
  </section>
}
