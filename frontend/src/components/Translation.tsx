import { useEffect, useRef, useState } from 'react'
import { ChevronDown, Copy, Download, Languages, LoaderCircle, RefreshCw, X } from 'lucide-react'
import { usageLine, type AiSupport } from '@/components/AiModes'
import { api, responseError, saveBlob, sendJson } from '@/lib/api'
import { prettyError, type Job } from '@/lib/jobs'
import { useElapsed } from '@/lib/useElapsed'
import { timecode, untimed, type Segment } from '@/lib/transcript'
import { transcriptDigest } from '@/lib/transcriptDigest'
import { speakerDisplayName, type SpeakerNames } from '@/lib/transcriptExport'
import type { Documents } from '@/lib/useDocuments'

type Line = { start: number; end: number; text: string; speaker?: string }
type Saved = { mode: string; language?: string; items?: unknown; model?: string; source_digest?: string; saved?: boolean; warning?: string; usage?: unknown }

const FORMATS = [['srt', 'SRT'], ['vtt', 'VTT'], ['txt', 'TXT']]
// A reply is data: only lines with text are shown.
const lines = (items: unknown): Line[] => Array.isArray(items) ? items.flatMap(item => item && typeof item.text === 'string'
  ? [{ start: Number(item.start) || 0, end: Number(item.end) || 0, text: item.text, ...(typeof item.speaker === 'string' ? { speaker: item.speaker } : {}) }] : []) : []

type Props = {
  job: Job; rows: Segment[]; names: SpeakerNames; languages: Record<string, string>; support: AiSupport; filename?: string
  docs: Documents; beforeSend: () => Promise<void>
  providerLabel?: string
}

/** A saved transcript in another language, made by NVIDIA NIM when asked. The transcript itself is not changed. */
export function Translation({ job, rows, names, languages, support, filename, docs, beforeSend, providerLabel = 'NVIDIA NIM' }: Props) {
  const saved = (job.ai_results ?? []).filter(item => item.mode === 'translation') as Saved[]
  const kept = saved.filter(item => item.saved !== false)
  const codes = Object.keys(languages)
  const [choice, setChoice] = useState(''), [open, setOpen] = useState(false)
  const [sending, setSending] = useState(''), [error, setError] = useState({ language: '', message: '', retry: false }), [notice, setNotice] = useState('')
  const translationController = useRef<AbortController | null>(null)
  const reconnectStop = useRef(false)
  const language = choice || saved[saved.length - 1]?.language || ''
  const elapsed = useElapsed(Boolean(sending))
  const runningKey = JSON.stringify(Array.isArray(job.ai_running) ? job.ai_running : [])
  useEffect(() => {
    const running = (Array.isArray(job.ai_running) ? job.ai_running : []) as string[]
    const flight = running.find(item => item.startsWith('translation:'))
    const code = flight?.slice('translation:'.length) || ''
    if (!code || saved.some(item => item.language === code) || translationController.current) return
    reconnectStop.current = false
    setChoice(code); setOpen(true); setSending(code)
    let stopped = false
    const poll = async () => {
      while (!stopped && !reconnectStop.current) {
        await new Promise(resolve => window.setTimeout(resolve, 800))
        if (stopped || reconnectStop.current) return
        try {
          const next = await api<Job & { ai_running?: string[]; ai_results?: Saved[] }>(`/api/jobs/${encodeURIComponent(job.id)}`)
          if (stopped || reconnectStop.current) return
          docs.updateJob(job.id, prev => ({ ...prev, ...next }))
          const ready = (next.ai_results ?? []).some(item => item.mode === 'translation' && (item as Saved).language === code)
          const still = (next.ai_running ?? []).includes(`translation:${code}`)
          if (ready || !still) {
            setSending('')
            if (ready) setNotice(`The ${nameOf(code)} translation is ready.`)
            else setError({ language: code, message: 'This translation stopped before a result was saved.', retry: true })
            return
          }
        } catch { /* keep polling; a later read can still find the saved translation */ }
      }
    }
    void poll()
    return () => { stopped = true }
  }, [job.id, runningKey])
  const result = saved.find(item => item.language === language)
  const translated = lines(result?.items)
  const tokens = usageLine(result?.usage)
  const nameOf = (code: string) => languages[code] ?? code
  // The same fingerprint the engine took: every line, with speakers under the names shown.
  const stale = Boolean(result?.source_digest) && result!.source_digest !== transcriptDigest(rows.map(row => ({ speaker: row.speaker && speakerDisplayName(row.speaker, names), text: row.text })))

  const translate = async () => {
    const wanted = language
    const controller = new AbortController()
    translationController.current = controller
    setSending(wanted); setError({ language: '', message: '', retry: false }); setNotice('')
    try {
      await beforeSend()  // the engine translates what it has saved
      if (controller.signal.aborted) return
      const reply = await api<Saved>(`/api/jobs/${encodeURIComponent(job.id)}/translation`, { ...sendJson('POST', { language: wanted }), signal: controller.signal })
      if (controller.signal.aborted) return
      docs.updateJob(job.id, prev => ({ ...prev, ai_results: [...(prev.ai_results ?? []).filter(item => item.mode !== 'translation' || (item as Saved).language !== wanted), reply as never] }))
      setNotice(`The ${nameOf(wanted)} translation is ready${reply.saved === false ? ', but it was not saved' : ''}.`)
    } catch (e) {
      if (controller.signal.aborted) return
      setError({ language: wanted, message: prettyError(e), retry: true })
    } finally {
      if (translationController.current === controller) translationController.current = null
      setSending('')
    }
  }
  const cancelTranslation = () => {
    const controller = translationController.current
    if (!sending) return
    reconnectStop.current = true
    translationController.current = null
    void api(`/api/jobs/${encodeURIComponent(job.id)}/translation/cancel`, sendJson('POST', { language: sending })).catch(() => undefined)
    controller?.abort()
    setSending('')
    setNotice('Translation stopped.')
  }
  const copy = async () => {
    try { await navigator.clipboard.writeText(translated.map(line => line.speaker ? `${line.speaker}: ${line.text}` : line.text).join('\n')); setNotice('Translation copied.') }
    catch { setNotice('Clipboard access was blocked by the browser.') }
  }
  const download = async (format: string) => {
    const title = `${filename?.replace(/\.[^.]+$/, '') || 'transcript'} (${nameOf(language)})`.slice(0, 255)
    setNotice('')
    try {
      const response = await fetch('/api/render', sendJson('POST', { format, title, segments: translated }))
      if (!response.ok) throw await responseError(response)
      saveBlob(await response.blob(), `${title}.${format}`)
    } catch (e) { setError({ language, message: prettyError(e), retry: false }) }
  }
  const blocked = support.checked && !support.available ? support.reason : null

  return <details className="translation" open={open} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary><span><Languages size={14}/> Translate{kept.length ? ` · ${kept.length} saved` : ''}</span><ChevronDown size={14}/></summary>
    {open && <div className="translation-body">
      <p className="field-hint" id="translation-notice">Translating sends the transcript text, never the audio, to {providerLabel}. Saved translations open without sending anything.</p>
      <div className="translation-bar">
        <span className="select-wrap"><select aria-label="Translation language" value={language} onChange={e => { setChoice(e.target.value); setNotice('') }}>
          <option value="">Choose a language…</option>
          {codes.concat(saved.flatMap(item => item.language && !codes.includes(item.language) ? [item.language] : []))
            .map(code => <option key={code} value={code}>{nameOf(code)}{kept.some(item => item.language === code) ? ' · saved' : ''}</option>)}
        </select><ChevronDown size={15}/></span>
        <button type="button" className="button-secondary" aria-describedby="translation-notice" onClick={() => void translate()}
          disabled={!language || !codes.includes(language) || Boolean(sending) || !support.available}>{result ? 'Translate again' : 'Translate'}</button>
        {sending && <button type="button" className="button-secondary icon-only" onClick={cancelTranslation} aria-label="Cancel translation" title="Cancel translation"><X size={15}/></button>}
      </div>
      {blocked && <p className="ai-hint">{blocked}</p>}
      <p className="field-hint translation-status" role="status">{sending ? <><LoaderCircle size={12} className="spin"/> Translating into {nameOf(sending)}. This can take a few minutes. {elapsed}s elapsed.</> : notice}</p>
      {error.message && error.language === language && <>
        <div className="dialog-error" role="alert">{error.message}</div>
        {error.retry && <button type="button" className="button-secondary" onClick={() => void translate()}
          disabled={!language || !codes.includes(language) || Boolean(sending) || !support.available}><RefreshCw size={14}/> Retry translation</button>}
      </>}
      {result && <section aria-label={`${nameOf(language)} translation`} className="translation-result">
        {result.saved === false && <div className="alert" role="alert"><div><strong>This translation was not saved.</strong><span>{result.warning}</span></div></div>}
        {stale && <div className="alert" role="status"><div><strong>The transcript has changed since this was translated.</strong><span>Translate again to match the current text.</span></div></div>}
        <ol className="translation-lines" tabIndex={0} aria-label="Translated lines">{translated.map((line, index) =>
          <li key={index}><span className="translation-time">{untimed(rows) ? index + 1 : timecode(line.start)}</span><span dir="auto" lang={language}>{line.speaker && <strong>{line.speaker}: </strong>}{line.text}</span></li>)}</ol>
        <div className="ai-result-actions">
          <button type="button" className="button-secondary icon-only" onClick={() => void copy()} aria-label="Copy translation" title="Copy translation"><Copy size={14}/></button>
          {FORMATS.filter(([format]) => format === 'txt' || !untimed(rows)).map(([format, label]) => <button key={format} type="button" className="button-secondary" onClick={() => void download(format)} aria-label={`Download translation as ${label}`}><Download size={14}/> {label}</button>)}
        </div>
        {tokens && <p className="field-hint">{tokens}</p>}
        <p className="field-hint">Written by {result.model ?? providerLabel}. Check it before you rely on it.</p>
      </section>}
    </div>}
  </details>
}
