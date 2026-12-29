import { useState } from 'react'
import { Volume2 } from 'lucide-react'
import { api, sendJson } from '@/lib/api'
import { readableError } from '@/lib/errors'
import { useJobVoices, voicesChanged } from '@/lib/knownSpeakers'
import { MAX_SPEAKER_NAME } from '@/lib/projectFile'
import { speakerDisplayName, type SpeakerNames as Names } from '@/lib/transcriptExport'
import { timecode, type Segment } from '@/lib/transcript'

// The three longest passages a voice speaks, so a person can tell who it is before naming it.
const voiceSamples = (rows: Segment[], label: string) => rows.filter(row => row.speaker === label && row.text.trim()).sort((a, b) => (b.end - b.start) - (a.end - a.start)).slice(0, 3).sort((a, b) => a.start - b.start)

export function SpeakerNames({ rows, labels, names, unsaved, playable, onRename, onPlay, voiceJobId, recognised }: { voiceJobId?: string; recognised?: Names; rows: Segment[]; labels: string[]; names: Names; unsaved: boolean; playable: boolean; onRename: (label: string, name: string) => void; onPlay: (seconds: number) => void }) {
  const voices = useJobVoices(voiceJobId)
  const [saved, setSaved] = useState<{ text: string; failed?: boolean }>({ text: '' })
  const remember = async (label: string, name: string) => {
    setSaved({ text: '' })
    try {
      await api('/api/known-speakers', sendJson('POST', { job_id: voiceJobId, label, name }))
      setSaved({ text: `Saved the voice of ${name}. Later recordings can recognise it.` }); voicesChanged()
    } catch (error) { setSaved({ text: readableError(error), failed: true }) }
  }
  return <div className="speaker-names">
    <span className="field-hint">Names replace the speaker labels on screen and in exports. Clear a name to show the original label again.{unsaved && <strong role="status"> Names are not saved to History yet; they will be tried again shortly.</strong>}</span>
    <div className="speaker-name-grid">{labels.map(label => <div className="speaker-name-field" key={label}>
      <span>{label}</span>
      <input aria-label={`Name for ${label}`} value={names[label] ?? ''} placeholder={label} maxLength={MAX_SPEAKER_NAME} onChange={e => onRename(label, e.target.value)}/>
      {playable && <span className="voice-samples" role="group" aria-label={`Hear ${label}`}>{voiceSamples(rows, label).map((sample, index) => <button key={sample.id} type="button" className="button-secondary icon-only" onClick={() => onPlay(sample.start)} aria-label={`Hear ${label}, sample ${index + 1}, from ${timecode(sample.start)}`} title={`Play sample ${index + 1} of ${label}`}><Volume2 size={14}/></button>)}</span>}
      {labels.length > 1 && <select aria-label={`Same person as, for ${label}`} value="" onChange={e => { if (e.target.value) onRename(label, speakerDisplayName(e.target.value, names)) }}><option value="">Same person as…</option>{labels.filter(other => other !== label).map(other => <option key={other} value={other}>{speakerDisplayName(other, names)}</option>)}</select>}
      {recognised?.[label] && names[label] === recognised[label]
        ? <span className="voice-note">Recognised from a saved voice, so check it. <button type="button" className="text-button" aria-label={`Undo the recognised name for ${label}`}
            onClick={e => { e.currentTarget.closest('.speaker-name-field')?.querySelector('input')?.focus(); onRename(label, '') }}>Undo</button></span>
        : voices.enabled && voices.labels.includes(label) && names[label]?.trim() && <button type="button" className="text-button voice-note" aria-label={`Remember this voice, ${label}`}
            onClick={() => void remember(label, names[label].trim())}>Remember this voice</button>}
    </div>)}</div>
    {saved.text && <span className="field-hint" role={saved.failed ? 'alert' : 'status'}>{saved.text}</span>}
  </div>
}
