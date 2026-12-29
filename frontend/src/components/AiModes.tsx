import { Component, type ReactNode } from 'react'
import { Copy, LoaderCircle, RefreshCw, X } from 'lucide-react'
import { useElapsed } from '@/lib/useElapsed'

export type AiMode = 'off' | 'summary' | 'action_items' | 'summary_cited' | 'action_items_cited' | 'speaker_names'
// A cited item: its quote was checked word for word against the segment it points to.
export type AiItem = { statement?: string; task?: string; owner?: string | null; due?: string | null; label?: string; name?: string; quote: string; start?: number | null; speaker?: string | null }
export type AiUsage = { prompt_tokens: number; completion_tokens: number; total_tokens: number }
export type AiResult = { mode: string; text: string; model?: string; created_at?: number; items?: AiItem[]; dropped?: number; windows_failed?: number; source_digest?: string; usage?: AiUsage }
export type AiSupport = { checked: boolean; available: boolean; reason: string | null }
export type AiProviderId = 'nvidia' | 'freerouter'
export type AiProvider = { id: AiProviderId; label: string }

const PROVIDERS: Array<[AiProviderId, string]> = [['nvidia', 'NVIDIA NIM'], ['freerouter', 'FreeRouter']]
const OPTIONS: Array<[AiMode, string]> = [['off', 'Off'], ['summary', 'Summary'], ['action_items', 'Action items'], ['summary_cited', 'Recap + quotes'], ['action_items_cited', 'Tasks + quotes'], ['speaker_names', 'Suggest names']]
const TITLES: Record<Exclude<AiMode, 'off'>, string> = { summary: 'Summary', action_items: 'Action items', summary_cited: 'Recap with quotes', action_items_cited: 'Tasks with quotes', speaker_names: 'Suggested names' }
const cx = (...xs: Array<string | false | undefined | null>) => xs.filter(Boolean).join(' ')

type Props = {
  support: AiSupport
  ready: boolean
  empty?: boolean
  mode: AiMode
  result?: AiResult
  // The transcript changed after this result was written: say so, and offer a fresh run.
  stale?: boolean
  pending: boolean
  error: string
  // Modes this transcript already has a saved result for: opening one shows it and sends nothing.
  saved?: string[]
  onSelect: (mode: AiMode) => void
  onRun: () => void
  onCopy: (text: string) => void
  // Optional: the owner aborts the pending request here. Cancel always returns the switch to Off.
  onCancel?: () => void
  onSeek?: (seconds: number) => void
  onUseName?: (label: string, name: string) => void
  namedLabels?: Record<string, string>
  // Where the transcript text goes. Without onProvider the switch is not shown.
  provider?: AiProvider
  onProvider?: (id: AiProviderId) => void
}

const validStart = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value < 86400 * 7
const tokenCount = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value >= 0
export const usageLine = (usage: unknown, label = 'NVIDIA NIM') => {
  if (!usage || typeof usage !== 'object' || Array.isArray(usage)) return null
  const counts = usage as Record<string, unknown>
  if (!tokenCount(counts.prompt_tokens) || !tokenCount(counts.completion_tokens) || !tokenCount(counts.total_tokens)) return null
  return `${label} used ${counts.prompt_tokens} prompt tokens and ${counts.completion_tokens} completion tokens (${counts.total_tokens} total).`
}
const shortName = (name: string) => name.length > 40 ? `${name.slice(0, 40)}…` : name
// A reply from the server is data: keep only items that are objects, and show a bad shape as plain text.
const safeItems = (items: unknown): AiItem[] | undefined => Array.isArray(items) ? items.filter((item): item is AiItem => Boolean(item) && typeof item === 'object' && !Array.isArray(item)) : undefined

function AiModesPanel({ support, ready, empty, mode, result, stale, pending, error, saved, onSelect, onRun, onCopy, onCancel, onSeek, onUseName, namedLabels, provider, onProvider }: Props) {
  const cancel = () => { onCancel?.(); onSelect('off') }
  const elapsed = useElapsed(mode !== 'off' && pending)
  const providerName = provider?.label ?? 'NVIDIA NIM'
  const tokens = usageLine(result?.usage, providerName)
  const enabled = ready && support.available
  const usable = (value: AiMode) => enabled || (ready && (value === 'off' || Boolean(saved?.includes(value))))
  const hint = !support.checked ? 'Checking AI mode support…' : !support.available ? support.reason : !ready ? (empty ? 'AI modes need transcript text.' : 'AI modes are available once the transcript is complete.') : null
  return <div className="ai-modes">
    <div className="ai-modes-bar">
      {onProvider && <div className="ai-provider" role="radiogroup" aria-label="AI provider">
        {PROVIDERS.map(([id, label]) => <button key={id} type="button" role="radio" aria-checked={provider?.id === id} className={cx('ai-option', provider?.id === id && 'is-selected')} onClick={() => onProvider(id)}>{label}</button>)}
      </div>}
      <div className="ai-switcher" role="radiogroup" aria-label="AI mode">
        {OPTIONS.map(([value, label]) => <button key={value} type="button" role="radio" aria-checked={mode === value} disabled={!usable(value)} className={cx('ai-option', mode === value && 'is-selected')} title={saved?.includes(value) ? 'Saved result' : undefined} onClick={() => onSelect(value)}>{label}{saved?.includes(value) && <span className="ai-saved-dot"/>}</button>)}
      </div>
      <p className="ai-notice">Selecting a mode sends the transcript text, never the audio, to {providerName}. A dot marks a saved result, which opens without sending anything.</p>
    </div>
    {hint && <p className="ai-hint">{hint}</p>}
    {mode !== 'off' && (pending
      ? <div className="ai-status"><span role="status" className="ai-status-text"><LoaderCircle size={15} className="spin"/> Generating {TITLES[mode].toLowerCase()}. This can take a few minutes. {elapsed}s elapsed.</span><button type="button" className="button-secondary icon-only" onClick={cancel} aria-label="Cancel" title="Cancel this AI request"><X size={14}/></button></div>
      : error
        ? <div className="ai-error" role="alert"><div><strong>{TITLES[mode]} could not be generated.</strong><span>{error}</span></div><button type="button" className="button-secondary" onClick={onRun} disabled={!enabled}><RefreshCw size={14}/> Retry</button></div>
        : result
          ? <section className="ai-result" aria-label={`${TITLES[mode]} result`}>
              {stale && <div className="alert" role="status"><div><strong>The transcript has changed since this was written.</strong><span>Regenerate to match the current text. Quotes and timestamps may not line up until you do.</span></div></div>}
              <div className="ai-result-head"><h3>{TITLES[mode]}</h3><div className="ai-result-actions"><button type="button" className="button-secondary icon-only" onClick={onRun} disabled={!enabled} aria-label="Regenerate" title="Regenerate this result"><RefreshCw size={14}/></button><button type="button" className="button-secondary icon-only" onClick={() => onCopy(result.text)} aria-label="Copy AI result" title="Copy AI result"><Copy size={14}/></button></div></div>
              {safeItems(result.items)
                ? <>
                    <ol className="ai-items">{safeItems(result.items)!.map((item, index) => {
                      const text = (value: unknown) => typeof value === 'string' ? value : ''
                      const title = text(item.statement) || text(item.task) || (text(item.label) && text(item.name) ? `${text(item.label)} is ${shortName(text(item.name))}` : '')
                      const taken = Boolean(item.label && namedLabels?.[item.label]?.trim())
                      return <li key={index}>
                        <div>{title}{(text(item.owner) || text(item.due)) && <span className="ai-item-meta"> · {text(item.owner) || 'Owner not named'}{text(item.due) ? ` · due ${text(item.due)}` : ''}</span>}</div>
                        {text(item.quote) && <blockquote dir="auto">“{text(item.quote)}”</blockquote>}
                        <div className="ai-result-actions">
                          {validStart(item.start) && onSeek && <button type="button" className="button-secondary" onClick={() => onSeek(item.start as number)}>Play from {Math.floor(item.start / 60)}:{String(Math.floor(item.start % 60)).padStart(2, '0')}</button>}
                          {text(item.label) && text(item.name) && onUseName && <button type="button" className="button-secondary" disabled={taken} onClick={() => onUseName(text(item.label), text(item.name))}>{taken ? 'Already named' : `Use “${shortName(text(item.name))}”`}</button>}
                        </div>
                      </li>
                    })}</ol>
                    {!safeItems(result.items)!.length && <div className="ai-text">Nothing could be confirmed from the transcript.</div>}
                    {Boolean(result.dropped) && <small>{result.dropped} item(s) were left out because their quote was not found in the transcript.</small>}
                  </>
                : <div className="ai-text" dir="auto">{result.text}</div>}
              {Boolean(result.windows_failed) && <small>{result.windows_failed === 1 ? '1 transcript window could not be checked.' : `${result.windows_failed} transcript windows could not be checked.`}</small>}
              {tokens && <small>{tokens}</small>}
              <small>Written by {result.model ?? providerName}. {result.items ? 'Each quote was checked against the transcript.' : 'Check it against the transcript before you rely on it.'}</small>
            </section>
          : null)}
  </div>
}

// A bad reply must not take the transcript down with it: a failure inside the AI panel shows a message instead.
class AiBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed
      ? <div className="ai-error" role="alert"><div><strong>The AI result could not be shown.</strong><span>The reply was not in the expected shape. Your transcript is unaffected.</span></div><button type="button" className="button-secondary" onClick={() => this.setState({ failed: false })}>Dismiss</button></div>
      : this.props.children
  }
}

export function AiModes(props: Props) {
  return <AiBoundary><AiModesPanel {...props} /></AiBoundary>
}
