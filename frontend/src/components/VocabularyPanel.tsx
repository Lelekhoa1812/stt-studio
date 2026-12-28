import { useEffect, useRef, useState, type FormEvent } from 'react'
import { BookA, ChevronDown, LoaderCircle, X } from 'lucide-react'
import { api, sendJson } from '@/lib/api'
import { readableError } from '@/lib/errors'

type Rule = { from: string; to: string }
type Words = { terms: string[]; replacements: Rule[] }
const MAX_ENTRIES = 200, MAX_LENGTH = 80
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase()
const tidy = (value: string) => value.trim().replace(/\s+/g, ' ')

/** The person's own words: terms given to the model as a hint, and fixes applied to finished text. */
export function VocabularyPanel({ online, termsUsed }: { online: boolean; termsUsed: boolean }) {
  const [open, setOpen] = useState(false), [words, setWords] = useState<Words | null>(null)
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('')
  const [term, setTerm] = useState(''), [from, setFrom] = useState(''), [to, setTo] = useState('')
  const termInput = useRef<HTMLInputElement>(null), fromInput = useRef<HTMLInputElement>(null)
  const body = useRef<HTMLDivElement>(null), refocus = useRef<{ list: string; index: number } | null>(null)

  const load = async () => {
    setError('')
    try { setWords(await api<Words>('/api/vocabulary')) } catch (e) { setError(readableError(e)) }
  }
  useEffect(() => { if (open && online) void load() }, [open, online])
  // A removed entry takes its button with it, so the focus goes to the next one, or back to the field.
  useEffect(() => {
    const target = refocus.current
    if (!target || busy) return
    refocus.current = null
    const buttons = body.current?.querySelectorAll<HTMLButtonElement>(`[data-list="${target.list}"] button`)
    const next = buttons?.[Math.min(target.index, buttons.length - 1)]
    if (next) next.focus(); else (target.list === 'terms' ? termInput : fromInput).current?.focus()
  }, [words, busy])

  // The list is read again before each change, so words added in another window are kept.
  const change = async (update: (current: Words) => Words, done: string) => {
    setBusy(true); setError(''); setNotice('')
    try {
      const current = await api<Words>('/api/vocabulary')
      setWords(await api<Words>('/api/vocabulary', sendJson('PUT', update(current))))
      setNotice(done); return true
    } catch (e) { setError(readableError(e)); return false } finally { setBusy(false) }
  }
  const addTerm = async (event: FormEvent) => {
    event.preventDefault()
    const value = tidy(term)
    if (!value || busy) return
    const known = words?.terms.find(saved => saved.toLowerCase() === value.toLowerCase())
    if (known) { setError(`“${known}” is already saved.`); return }
    if (await change(current => ({ ...current, terms: [...current.terms, value] }), `Added “${value}”.`)) setTerm('')
  }
  const addRule = async (event: FormEvent) => {
    event.preventDefault()
    const rule = { from: tidy(from), to: tidy(to) }
    if (!rule.from || busy) return
    if (rule.from === rule.to) { setError('The two sides are the same, so there is nothing to fix.'); return }
    const added = await change(current => ({ ...current, replacements: [...current.replacements.filter(item => !same(item.from, rule.from)), rule] }),
      `Saved the fix for “${rule.from}”.`)
    if (added) { setFrom(''); setTo(''); fromInput.current?.focus() }
  }
  const removeTerm = (value: string, index: number) => {
    if (busy) return
    refocus.current = { list: 'terms', index }
    void change(current => ({ ...current, terms: current.terms.filter(item => item !== value) }), `Removed “${value}”.`)
  }
  const removeRule = (rule: Rule, index: number) => {
    if (busy) return
    refocus.current = { list: 'fixes', index }
    void change(current => ({ ...current, replacements: current.replacements.filter(item => !same(item.from, rule.from)) }), `Removed the fix for “${rule.from}”.`)
  }

  return <details className="panel vocabulary-panel" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>
      <span className="step-icon"><BookA size={14}/></span>
      <span className="vocabulary-title"><h2>Vocabulary and fixes</h2><span>Names and words to get right.</span></span>
      <ChevronDown size={14}/>
    </summary>
    <div className="vocabulary-body" ref={body}>
      {!online ? <p className="field-hint">Start the local engine to see your saved words.</p> : !words
        ? error ? <><div className="dialog-error" role="alert">{error}</div><button type="button" className="button-secondary" onClick={() => void load()}>Try again</button></>
          : <p className="project-loading"><LoaderCircle size={16} className="spin"/> Reading your words…</p>
        : <>
          <section aria-labelledby="terms-heading">
            <h3 id="terms-heading">Terms <span>{words.terms.length} / {MAX_ENTRIES}</span></h3>
            <p className="field-hint" id="terms-hint">A hint to the model, so it is more likely to spell these right. Faster-whisper models and Qwen3-ASR take it.{termsUsed ? '' : ' The model selected now does not.'}</p>
            <form className="vocabulary-form" onSubmit={addTerm}>
              <input ref={termInput} aria-label="New term" aria-describedby="terms-hint" placeholder="A name or technical word" value={term} maxLength={MAX_LENGTH} onChange={e => setTerm(e.target.value)}/>
              <button type="submit" className="button-secondary" aria-disabled={busy || !tidy(term) || words.terms.length >= MAX_ENTRIES} disabled={words.terms.length >= MAX_ENTRIES}>Add term</button>
            </form>
            {words.terms.length > 0 && <ul className="tag-list vocabulary-terms" data-list="terms" aria-label="Saved terms">{words.terms.map((value, index) =>
              <li key={value} className="tag-chip"><bdi>{value}</bdi><button type="button" onClick={() => removeTerm(value, index)} aria-label={`Remove the term ${value}`}><X size={12}/></button></li>)}</ul>}
          </section>
          <section aria-labelledby="fixes-heading">
            <h3 id="fixes-heading">Fixes <span>{words.replacements.length} / {MAX_ENTRIES}</span></h3>
            <p className="field-hint">Rewrites finished text in new transcriptions, ignoring capitals. You can restore the original from the transcript.</p>
            <form className="vocabulary-form" onSubmit={addRule}>
              <input ref={fromInput} aria-label="Text to replace" placeholder="When it writes…" value={from} maxLength={MAX_LENGTH} onChange={e => setFrom(e.target.value)}/>
              <input aria-label="Replace it with" placeholder="Write this instead" value={to} maxLength={MAX_LENGTH} onChange={e => setTo(e.target.value)}/>
              <button type="submit" className="button-secondary" aria-disabled={busy || !tidy(from)} disabled={words.replacements.length >= MAX_ENTRIES && !words.replacements.some(item => same(item.from, tidy(from)))}>Add fix</button>
            </form>
            {words.replacements.length > 0 && <ul className="vocabulary-rules" data-list="fixes" aria-label="Saved fixes">{words.replacements.map((rule, index) =>
              <li key={rule.from}><span><bdi>{rule.from}</bdi> <span aria-hidden="true">→</span><span className="sr-only">becomes</span> {rule.to ? <bdi>{rule.to}</bdi> : <em>removed</em>}</span>
                <button type="button" className="icon-button" onClick={() => removeRule(rule, index)} aria-label={`Remove the fix for ${rule.from}`}><X size={14}/></button></li>)}</ul>}
          </section>
          {error && <div className="dialog-error" role="alert">{error}</div>}
        </>}
      <p className="history-tools-result" role="status">{notice}</p>
    </div>
  </details>
}
