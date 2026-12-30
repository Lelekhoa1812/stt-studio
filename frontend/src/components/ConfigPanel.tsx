import { useMemo, useState } from 'react'
import * as Switch from '@radix-ui/react-switch'
import { ChevronDown, Download, LoaderCircle, Plus, Settings2, SlidersHorizontal, Sparkles } from 'lucide-react'
import { SpeakerLabelOption, type SpeakerSupport } from '@/components/SpeakerLabelOption'
import { AUTO, languageGroups, languageName, PARAKEET_EUROPEAN } from '@/lib/languages'
import { capabilitiesOf, type Model } from '@/lib/models'
import { publisherDisplayName } from '@/lib/publishers'

const PROMPT_MAX = 1000

export type RunSettings = { model: string; compute: string; language: string; beam: number; vad: boolean; prompt: string }
type Props = {
  settings: RunSettings; onChange: (change: Partial<RunSettings>) => void
  models: Model[]; computeTypes: string[]; languages?: string[]; beamMax: number
  languageHint: string; onLanguage: (code: string) => void; defaultLanguage: string
  translate: boolean; onTranslate: (value: boolean) => void
  keepAudio: boolean; onKeepAudio: (value: boolean) => void
  markUnsure: boolean; canMarkUnsure: boolean; onMarkUnsure: (value: boolean) => void
  batched: boolean; canBatch: boolean; onBatched: (value: boolean) => void
  labelSpeakers: boolean; speakerSupport: SpeakerSupport; onLabelSpeakers: (value: boolean) => void
  onAddModel: (id: string) => boolean
  disabled: boolean; offline: boolean; loaded: boolean; loading: boolean; onLoad: () => void
}

export function ModelOptions({ models }: { models: Model[] }) {
  const families = [...new Set(models.map(item => item.family || 'Whisper'))]
  return <>{families.map(family => <optgroup key={family} label={family}>{models.filter(item => (item.family || 'Whisper') === family).map(item => <option key={item.id} value={item.id}>{item.name}{item.size ? ` · ${item.size}` : ''}{item.cached ? ' · downloaded' : ''}</option>)}</optgroup>)}</>
}

export function LanguageOptions({ languages }: { languages?: string[] }) {
  const groups = useMemo(() => languageGroups(languages), [languages])
  return <>
    <option value={AUTO[0]}>{AUTO[1]}</option>
    {groups.common.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
    {groups.others.length > 0 && <optgroup label="More languages">{groups.others.map(([code, name]) => <option key={code} value={code}>{name}</option>)}</optgroup>}
  </>
}

// Only a static mark and a name are shown. The browser never fetches publisher images, so loading a model list makes no Hugging Face requests.
function PublisherMark({ model }: { model?: Model }) {
  const name = model?.publisher ? publisherDisplayName(model.publisher) : ''
  return <a className="model-symbol" href={model?.publisher_url} target="_blank" rel="noreferrer" aria-label={`Open ${name || 'publisher'} profile on Hugging Face`} title={`${name || 'Model'} · model publisher`}><Sparkles size={16}/></a>
}

const computeLabel = (type: string) => type === 'int8' ? 'Int8 · less memory' : type === 'float16' ? 'Float16 · faster on NVIDIA GPUs' : type

export function ConfigPanel({ settings, onChange, models, computeTypes, languages, beamMax, languageHint, onLanguage, defaultLanguage, translate, onTranslate, keepAudio, onKeepAudio, markUnsure, canMarkUnsure, onMarkUnsure, batched, canBatch, onBatched, labelSpeakers, speakerSupport, onLabelSpeakers, onAddModel, disabled, offline, loaded, loading, onLoad }: Props) {
  const { model, compute, language, beam, vad, prompt } = settings
  const [filter, setFilter] = useState(''), [customId, setCustomId] = useState('')
  const selected = models.find(item => item.id === model)
  const caps = capabilitiesOf(selected)
  const hosted = Boolean(selected?.capabilities?.hosted)  // FreeRouter speech: nothing to download or load here
  const autoOnly = caps.languageHint === 'auto'
  const parakeetMiss = selected?.languages === '25 European languages' && defaultLanguage !== 'auto' && !PARAKEET_EUROPEAN.has(defaultLanguage)
  const batching = batched && canBatch
  const shown = useMemo(() => { const term = filter.trim().toLowerCase(); if (!term) return models; return models.filter(item => item.id === model || [item.name, item.family, item.publisher, item.runtime, item.id].some(value => String(value ?? '').toLowerCase().includes(term))) }, [models, filter, model])
  const addCustom = () => { if (onAddModel(customId.trim())) setCustomId('') }
  return <div className="panel config-panel">
    <div className="panel-heading"><div className="step-icon"><SlidersHorizontal size={14}/></div><div><h2>Configure your run</h2><p>Choose a model and fine-tune recognition.</p></div></div>
    <div className="model-filter"><input type="search" aria-label="Search list" placeholder="Filter models by name, family or runtime" value={filter} onChange={e => setFilter(e.target.value)} disabled={disabled}/>{filter.trim() && <span className="field-hint">{shown.length} of {models.length} shown</span>}</div>
    <div className="config-grid">
      <label className="field"><span className="field-label">Model</span><span className="select-wrap"><select value={model} disabled={disabled} onChange={e => onChange({ model: e.target.value })}><ModelOptions models={shown}/></select><ChevronDown size={15}/></span><span className="field-hint">{selected?.description || 'Higher accuracy may take longer.'}</span></label>
      <label className="field"><span className="field-label">Language</span><span className="select-wrap"><select value={autoOnly ? 'auto' : language} disabled={disabled || autoOnly} onChange={e => onLanguage(e.target.value)}>
        <LanguageOptions languages={languages}/>
      </select><ChevronDown size={15}/></span><span className="field-hint">{autoOnly ? 'This model detects the language on its own.' : languageHint}</span></label>
    </div>
    {parakeetMiss && <p className="field-hint" role="status">{`Parakeet covers 25 European languages. Your default is ${languageName(defaultLanguage)}, which this model does not list.`}</p>}
    <div className="run-options">
      <div className="speaker-option"><label className="speaker-option-label"><input type="checkbox" checked={translate && caps.translation} disabled={disabled || !caps.translation} onChange={e => onTranslate(e.target.checked)} aria-describedby="translate-hint"/><strong>Translate to English</strong></label><small id="translate-hint">{caps.translation ? 'Writes English text from speech in another language. Runs on this Mac.' : 'This model cannot translate. Choose Small, Medium or Large v3.'}</small></div>
      <SpeakerLabelOption checked={labelSpeakers} support={speakerSupport} disabled={disabled} onChange={onLabelSpeakers}/>
      <div className="speaker-option"><label className="speaker-option-label"><input type="checkbox" checked={markUnsure && canMarkUnsure} disabled={disabled || !canMarkUnsure} onChange={e => onMarkUnsure(e.target.checked)} aria-describedby="unsure-hint"/><strong>Mark words to check</strong></label><small id="unsure-hint">{canMarkUnsure ? 'Lists words the model was unsure of under each line. Transcription is a little slower.' : 'This model cannot mark words. Choose a faster-whisper model.'}</small></div>
      <div className="speaker-option"><label className="speaker-option-label"><input type="checkbox" checked={batching} disabled={disabled || !canBatch} onChange={e => onBatched(e.target.checked)} aria-describedby="batched-hint"/><strong>Batched mode</strong></label><small id="batched-hint">{canBatch ? 'Can be faster on long recordings, but it can drop words there: in our 20-minute test it was less accurate than standard mode. Always skips silence. Text and Cancel update every few minutes of audio.' : 'This model cannot run in batches. Choose a faster-whisper model.'}</small></div>
      <div className="speaker-option"><label className="speaker-option-label"><input type="checkbox" checked={keepAudio} disabled={disabled} onChange={e => onKeepAudio(e.target.checked)} aria-describedby="keep-audio-hint"/><strong>Keep the audio in History</strong></label><small id="keep-audio-hint">Stores a copy on this Mac so you can play the saved transcript later. Off, the engine deletes its copy when the run ends.</small></div>
    </div>
    <details className="advanced"><summary><span><Settings2 size={14}/> Advanced options</span><ChevronDown size={14}/></summary><div className="advanced-body">
      {caps.computeTypes && <label className="field"><span className="field-label">Compute type</span><span className="select-wrap"><select value={compute} disabled={disabled} onChange={e => onChange({ compute: e.target.value })}>{computeTypes.map(type => <option key={type} value={type}>{computeLabel(type)}</option>)}</select><ChevronDown size={15}/></span>{compute === 'float16' && <span className="field-hint">Float16 is faster on NVIDIA GPUs and may be slower on Apple Silicon CPU runs.</span>}</label>}
      {caps.beamSize && <label className="field"><span className="field-label">Beam size <b>{beam}</b></span><input type="range" min="1" max={beamMax} value={beam} disabled={disabled} onChange={e => onChange({ beam: Number(e.target.value) })}/><span className="field-hint">Larger beams can improve accuracy, with slower processing.</span></label>}
      {caps.vad && <label className="toggle-row"><span><strong>Voice activity detection</strong><small>{batching ? 'Batched mode always uses it.' : 'Skip silent sections for faster results.'}</small></span><Switch.Root checked={vad || batching} disabled={disabled || batching} onCheckedChange={value => onChange({ vad: value })} className="radix-switch" aria-label="Voice activity detection"><Switch.Thumb className="radix-switch-thumb"/></Switch.Root></label>}
      {caps.initialPrompt && <label className="field prompt-field"><span className="field-label">Vocabulary hint <em>optional</em> <span className="prompt-count">{prompt.length} / {PROMPT_MAX}</span></span><textarea value={prompt} maxLength={PROMPT_MAX} disabled={disabled} onChange={e => onChange({ prompt: e.target.value })} placeholder="Names, technical terms, or phrases to recognise…" rows={2}/></label>}
      <div className="field custom-model-field"><span className="field-label">Custom model repository</span><div className="custom-model-input"><input aria-label="Custom model repository" value={customId} disabled={disabled} onChange={e => setCustomId(e.target.value)} placeholder="owner/model (CTranslate2 Whisper)"/><button type="button" className="button-secondary icon-only" disabled={disabled || !customId.trim()} onClick={addCustom} aria-label="Add custom model" title="Add custom model"><Plus size={15}/></button></div><span className="field-hint">Downloads on demand. The repository must contain a CTranslate2 Whisper model.</span></div>
    </div></details>
    <div className="model-row"><div className="model-meta"><PublisherMark model={selected}/><span><strong>{selected?.name || model}</strong><small>{hosted ? 'Hosted by FreeRouter · nothing to download' : loaded ? 'Model loaded and ready' : selected?.cached ? 'Downloaded · load to warm' : `Not loaded for ${caps.computeTypes ? compute : 'native'}`}</small></span></div>{!hosted && <button type="button" className="button-secondary icon-only" onClick={onLoad} disabled={disabled || offline} aria-busy={loading} aria-label="Load and warm model" title={loading ? 'Loading model…' : 'Load and warm model'}>{loading ? <LoaderCircle size={15} className="spin"/> : <Download size={15}/>}</button>}</div>
    {selected && hosted && <div className="model-provenance"><span>{selected.family}</span><span>Hosted</span><span>{selected.publisher} via FreeRouter</span><a href={selected.source_url} target="_blank" rel="noreferrer">Provider site ↗</a><small>Each transcription sends its audio to the provider. Times are approximate, one per piece.</small></div>}
    {selected && !hosted && !selected.cached && !loaded && <p className="field-hint first-download-note">First use downloads this model ({selected.size ?? 'size unknown'}) from Hugging Face. Load it now to avoid the wait on your first transcription.</p>}
    {selected && !hosted && <div className="model-provenance"><span>{selected.family || 'custom model'}</span><span>{selected.size ? `Size ${selected.size}` : 'Size unknown'}</span><span>{selected.runtime || 'CTranslate2'}</span>{selected.family_publisher && selected.family_publisher !== selected.publisher && <span>Upstream: {selected.family_publisher}</span>}{selected.license && <span>{selected.license} license</span>}<a href={selected.source_url || selected.publisher_url} target="_blank" rel="noreferrer">Model card ↗</a><small>Publisher link opens Hugging Face when clicked · size is approximate</small></div>}
  </div>
}
