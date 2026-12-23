import { memo, useEffect, useRef, type CSSProperties } from 'react'
import { Merge, Scissors } from 'lucide-react'
import { speakerDisplayName, type SpeakerNames } from '@/lib/transcriptExport'
import { timecode, wordIndex, type Segment } from '@/lib/transcript'

export type SegmentActions = {
  play: (seconds: number) => void
  change: (id: string, text: string) => void
  split: (id: string, caret: number) => void
  merge: (id: string) => void
}

export function SpeakerTag({ speaker, labels, names }: { speaker?: string; labels: string[]; names: SpeakerNames }) {
  return speaker ? <span className={`speaker-tag speaker-tone-${labels.indexOf(speaker) % 4}`} title={speaker}>{speakerDisplayName(speaker, names)}</span> : null
}

type RowProps = { segment: Segment; tone: number; speakerName?: string; isLast: boolean; isPlaying: boolean; isSelected: boolean; editable: boolean; playable: boolean; actions: SegmentActions; line?: number }

// Memoised: with thousands of lines, only the ones that changed are drawn again while audio plays or someone types.
const SegmentRow = memo(function SegmentRow({ segment, tone, speakerName, isLast, isPlaying, isSelected, editable, playable, actions, line }: RowProps) {
  const text = useRef<HTMLTextAreaElement>(null)
  const time = line ? `line ${line}` : timecode(segment.start)  // `line` is set when the transcript has no times
  // An edit can disable the button that was just pressed from the keyboard. The line then takes the focus.
  const edit = (button: HTMLButtonElement, action: () => void) => {
    const focused = document.activeElement === button
    action()
    if (focused) requestAnimationFrame(() => { if (button.disabled) text.current?.focus() })
  }
  const check = segment.unsure?.filter(word => wordIndex(segment.text, word) >= 0) ?? []
  const select = (word: string) => {
    const at = wordIndex(segment.text, word)
    text.current?.focus(); text.current?.setSelectionRange(at, at + word.length)
  }
  return <div className={`segment-row${isPlaying ? ' segment-active' : ''}${isSelected ? ' segment-selected' : ''}`} data-segment-id={segment.id} aria-current={isSelected ? 'true' : undefined}>
    {line ? <span className="timestamp" aria-hidden="true">{line}</span> : <button type="button" className="timestamp" onClick={() => actions.play(segment.start)} disabled={!playable} title={playable ? 'Play from this timestamp' : 'There is no audio to play for this transcript'}>{time}</button>}
    <div className="segment-text">
      {segment.speaker && <span className={`speaker-tag speaker-tone-${tone}`} title={segment.speaker}>{speakerName}</span>}
      <textarea ref={text} dir="auto" aria-label={`Transcript segment at ${time}`} value={segment.text} readOnly={!editable} onChange={e => actions.change(segment.id, e.target.value)} rows={1} style={{ '--rows': Math.max(1, Math.ceil(segment.text.length / 60)) } as CSSProperties}/>
      {check.length > 0 && <div className="unsure-words" role="group" aria-label={`Words to check at ${time}`}><span>Check:</span>{check.map(word =>
        <button type="button" key={word} onClick={() => select(word)} title={`Select “${word}” in this line`}><bdi>{word}</bdi></button>)}</div>}
    </div>
    {/* Pressing a button must not move focus out of the line, or the split position would be lost. */}
    {editable && <div className="segment-tools" onMouseDown={e => e.preventDefault()}>
      <button type="button" className="icon-button" aria-label="Split line at the cursor" title="Split at the cursor" disabled={!/\S\s+\S/.test(segment.text)} onClick={e => edit(e.currentTarget, () => actions.split(segment.id, text.current?.selectionStart ?? 0))}><Scissors size={14}/></button>
      <button type="button" className="icon-button" aria-label="Merge with the next line" title="Merge with the next line" disabled={isLast} onClick={e => edit(e.currentTarget, () => actions.merge(segment.id))}><Merge size={14}/></button>
    </div>}
  </div>
})

type ListProps = { rows: Segment[]; lastId?: string; labels: string[]; names: SpeakerNames; playingId?: string; selectedId: string | null; follow: boolean; editable: boolean; playable: boolean; actions: SegmentActions; numbers?: Map<string, number> }

export const SegmentList = memo(function SegmentList({ rows, lastId, labels, names, playingId, selectedId, follow, editable, playable, actions, numbers }: ListProps) {
  const list = useRef<HTMLDivElement>(null)
  // Scrolls only this list, never the page, and never while someone is typing in it.
  useEffect(() => {
    const box = list.current
    if (!box || !follow || !playingId || box.querySelector('textarea:focus')) return
    const row = box.querySelector<HTMLElement>(`[data-segment-id="${CSS.escape(playingId)}"]`)
    if (!row) return
    const top = row.offsetTop - box.offsetTop
    if (top < box.scrollTop || top + row.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTo({ top: top - box.clientHeight / 3, behavior: 'smooth' })
  }, [playingId, follow])
  return <div className="segments-list" ref={list}>
    {rows.map(segment => <SegmentRow key={segment.id} segment={segment} tone={segment.speaker ? labels.indexOf(segment.speaker) % 4 : 0} speakerName={segment.speaker && speakerDisplayName(segment.speaker, names)} isLast={segment.id === lastId} isPlaying={segment.id === playingId} isSelected={segment.id === selectedId} editable={editable} playable={playable} actions={actions} line={numbers?.get(segment.id)}/>)}
    {!rows.length && <div className="no-results" role="status" aria-live="polite">No matching lines. Try another search.</div>}
  </div>
})
