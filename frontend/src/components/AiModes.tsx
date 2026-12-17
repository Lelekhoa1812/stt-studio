import { Copy, LoaderCircle, RefreshCw, X } from 'lucide-react'

export type AiMode = 'off' | 'summary' | 'action_items' | 'summary_cited' | 'action_items_cited' | 'speaker_names'
// A cited item: its quote was checked word for word against the segment it points to.
export type AiItem = { statement?: string; task?: string; owner?: string | null; due?: string | null; label?: string; name?: string; quote: string; start?: number | null; speaker?: string | null }
export type AiResult = { mode: string; text: string; model?: string; created_at?: number; items?: AiItem[]; dropped?: number }
export type AiSupport = { checked: boolean; available: boolean; reason: string | null }

const OPTIONS: Array<[AiMode, string]> = [['off', 'Off'], ['summary', 'Summary'], ['action_items', 'Action items'], ['summary_cited', 'Recap + quotes'], ['action_items_cited', 'Tasks + quotes'], ['speaker_names', 'Suggest names']]
const TITLES: Record<Exclude<AiMode, 'off'>, string> = { summary: 'Summary', action_items: 'Action items', summary_cited: 'Recap with quotes', action_items_cited: 'Tasks with quotes', speaker_names: 'Suggested names' }
const cx = (...xs: Array<string | false | undefined | null>) => xs.filter(Boolean).join(' ')

type Props = {
  support: AiSupport
  ready: boolean
  mode: AiMode
  result?: AiResult
  pending: boolean
  error: string
  onSelect: (mode: AiMode) => void
  onRun: () => void
  onCopy: (text: string) => void
  // Optional: the owner aborts the pending request here. Cancel always returns the switch to Off.
  onCancel?: () => void
  onSeek?: (seconds: number) => void
  onUseName?: (label: string, name: string) => void
  namedLabels?: Record<string, string>
}

export function AiModes({ support, ready, mode, result, pending, error, onSelect, onRun, onCopy, onCancel, onSeek, onUseName, namedLabels }: Props) {
  const cancel = () => { onCancel?.(); onSelect('off') }
  const enabled = ready && support.available
  const hint = !support.checked ? 'Checking AI mode support…' : !support.available ? support.reason : !ready ? 'AI modes are available once the transcript is complete.' : null
  return <div className="ai-modes">
    <div className="ai-modes-bar">
      <div className="ai-switcher" role="radiogroup" aria-label="AI mode">
        {OPTIONS.map(([value, label]) => <button key={value} type="button" role="radio" aria-checked={mode === value} disabled={!enabled} className={cx('ai-option', mode === value && 'is-selected')} onClick={() => onSelect(value)}>{label}</button>)}
      </div>
      <p className="ai-notice">Selecting a mode sends the transcript text, never the audio, to NVIDIA NIM.</p>
    </div>
    {hint && <p className="ai-hint">{hint}</p>}
    {mode !== 'off' && (pending
      ? <div className="ai-status"><span role="status" className="ai-status-text"><LoaderCircle size={15} className="spin"/> Generating {TITLES[mode].toLowerCase()}. This can take up to two minutes.</span><button type="button" className="button-secondary" onClick={cancel}><X size={13}/> Cancel</button></div>
      : error
        ? <div className="ai-error" role="alert"><div><strong>{TITLES[mode]} could not be generated.</strong><span>{error}</span></div><button type="button" className="button-secondary" onClick={onRun} disabled={!enabled}><RefreshCw size={14}/> Retry</button></div>
        : result
          ? <section className="ai-result" aria-label={`${TITLES[mode]} result`}>
              <div className="ai-result-head"><h3>{TITLES[mode]}</h3><div className="ai-result-actions"><button type="button" className="button-secondary" onClick={onRun} disabled={!enabled}><RefreshCw size={14}/> Regenerate</button><button type="button" className="button-secondary" onClick={() => onCopy(result.text)}><Copy size={14}/> Copy AI result</button></div></div>
              {result.items
                ? <>
                    <ol className="ai-items">{result.items.map((item, index) => {
                      const title = item.statement ?? item.task ?? (item.label && item.name ? `${item.label} is ${item.name}` : '')
                      const taken = Boolean(item.label && namedLabels?.[item.label]?.trim())
                      return <li key={index}>
                        <div>{title}{(item.owner || item.due) && <span className="ai-item-meta"> · {item.owner ?? 'Owner not named'}{item.due ? ` · due ${item.due}` : ''}</span>}</div>
                        <blockquote>“{item.quote}”</blockquote>
                        <div className="ai-result-actions">
                          {typeof item.start === 'number' && onSeek && <button type="button" className="button-secondary" onClick={() => onSeek(item.start as number)}>Play from {Math.floor(item.start / 60)}:{String(Math.floor(item.start % 60)).padStart(2, '0')}</button>}
                          {item.label && item.name && onUseName && <button type="button" className="button-secondary" disabled={taken} onClick={() => onUseName(item.label as string, item.name as string)}>{taken ? 'Already named' : `Use “${item.name}”`}</button>}
                        </div>
                      </li>
                    })}</ol>
                    {!result.items.length && <div className="ai-text">Nothing could be confirmed from the transcript.</div>}
                    {Boolean(result.dropped) && <small>{result.dropped} item(s) were left out because their quote was not found in the transcript.</small>}
                  </>
                : <div className="ai-text">{result.text}</div>}
              <small>Written by {result.model ?? 'NVIDIA NIM'}. {result.items ? 'Each quote was checked against the transcript.' : 'Check it against the transcript before you rely on it.'}</small>
            </section>
          : null)}
  </div>
}
