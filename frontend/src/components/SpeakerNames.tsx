import { MAX_SPEAKER_NAME } from '@/lib/projectFile'
import { speakerDisplayName, type SpeakerNames as Names } from '@/lib/transcriptExport'
import { timecode, type Segment } from '@/lib/transcript'

// The three longest passages a voice speaks, so a person can tell who it is before naming it.
const voiceSamples = (rows: Segment[], label: string) => rows.filter(row => row.speaker === label && row.text.trim()).sort((a, b) => (b.end - b.start) - (a.end - a.start)).slice(0, 3).sort((a, b) => a.start - b.start)

export function SpeakerNames({ rows, labels, names, unsaved, playable, onRename, onPlay }: { rows: Segment[]; labels: string[]; names: Names; unsaved: boolean; playable: boolean; onRename: (label: string, name: string) => void; onPlay: (seconds: number) => void }) {
  return <div className="speaker-names">
    <span className="field-hint">Names replace the speaker labels on screen and in exports. Clear a name to show the original label again.{unsaved && <strong role="status"> Names are not saved to History yet; they will be retried on your next change.</strong>}</span>
    <div className="speaker-name-grid">{labels.map(label => <div className="speaker-name-field" key={label}>
      <span>{label}</span>
      <input aria-label={`Name for ${label}`} value={names[label] ?? ''} placeholder={label} maxLength={MAX_SPEAKER_NAME} onChange={e => onRename(label, e.target.value)}/>
      {playable && <span className="voice-samples" role="group" aria-label={`Hear ${label}`}>{voiceSamples(rows, label).map((sample, index) => <button key={sample.id} type="button" className="button-secondary" onClick={() => onPlay(sample.start)} aria-label={`Hear ${label}, sample ${index + 1}, from ${timecode(sample.start)}`}>Hear {index + 1}</button>)}</span>}
      {labels.length > 1 && <select aria-label={`Same person as, for ${label}`} value="" onChange={e => { if (e.target.value) onRename(label, speakerDisplayName(e.target.value, names)) }}><option value="">Same person as…</option>{labels.filter(other => other !== label).map(other => <option key={other} value={other}>{speakerDisplayName(other, names)}</option>)}</select>}
    </div>)}</div>
  </div>
}
