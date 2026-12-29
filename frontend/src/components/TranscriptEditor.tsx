import { useEffect, useMemo, useState, type KeyboardEvent, type RefObject } from 'react'
import { Check, CloudOff, HardDrive, LocateFixed, Redo2, Replace, RotateCcw, Search, Undo2, X } from 'lucide-react'
import { SegmentList, type SegmentActions } from '@/components/SegmentList'
import { SpeakerNames } from '@/components/SpeakerNames'
import { mergeWithNext, splitSegment, untimed, type Segment } from '@/lib/transcript'
import type { SpeakerNames as Names } from '@/lib/transcriptExport'
import type { Player } from '@/lib/usePlayer'
import type { Transcript } from '@/lib/useTranscript'

type Props = {
  transcript: Transcript; filtered: Segment[]; query: string; onQuery: (value: string) => void; searchRef: RefObject<HTMLInputElement | null>
  names: Names; namesUnsaved: boolean; voiceJobId?: string; recognisedNames?: Names; onRename: (label: string, name: string) => void
  player: Player; editable: boolean; busy: boolean; selectedId: string | null
  storageText: string; onReload: () => void; onRestore?: () => void; vocabularyFixes?: number
}

export function TranscriptEditor({ transcript, filtered, query, onQuery, searchRef, names, namesUnsaved, voiceJobId, recognisedNames, onRename, player, editable, busy, selectedId, storageText, onReload, onRestore, vocabularyFixes }: Props) {
  const { rows, edit } = transcript
  const playable = Boolean(player.src)
  const [follow, setFollow] = useState(true), [replacing, setReplacing] = useState(false)
  const [replaceText, setReplaceText] = useState(''), [matchCase, setMatchCase] = useState(false), [replaceCount, setReplaceCount] = useState<number | null>(null)
  useEffect(() => { setReplaceCount(null) }, [query, replaceText, matchCase])
  const labels = useMemo(() => [...new Set(rows.flatMap(row => row.speaker ? [row.speaker] : []))], [rows])
  const numbers = useMemo(() => untimed(rows) ? new Map(rows.map((row, i) => [row.id, i + 1])) : undefined, [rows])
  const playingId = player.playing ? rows.find(row => player.currentTime >= row.start && player.currentTime < row.end)?.id : undefined
  const { playAt } = player
  const actions = useMemo<SegmentActions>(() => ({
    play: playAt,
    change: (id, text) => edit(list => list.map(row => row.id === id ? { ...row, text } : row), id),
    split: (id, caret) => edit(list => splitSegment(list, id, caret)),
    merge: id => edit(list => mergeWithNext(list, id)),
  }), [edit, playAt])
  // Replaces every match in the editable segments. Copy and export read these segments, so they pick up the change.
  const replaceAll = () => {
    if (!query || !editable) return
    const pattern = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), matchCase ? 'g' : 'gi')
    const total = rows.reduce((sum, row) => sum + (row.text.match(pattern)?.length ?? 0), 0)
    if (total) edit(list => list.map(row => { const text = row.text.replace(pattern, () => replaceText); return text === row.text ? row : { ...row, text } }))
    setReplaceCount(total)
  }
  // The lines are controlled inputs, so the browser's own undo cannot be used for them.
  const undoKeys = (event: KeyboardEvent) => {
    if (!(event.metaKey || event.ctrlKey) || event.altKey || !(event.target as HTMLElement).matches('.segment-row *')) return
    const key = event.key.toLowerCase()
    if (key === 'z') { event.preventDefault(); if (event.shiftKey) transcript.redo(); else transcript.undo() }
    else if (key === 'y') { event.preventDefault(); transcript.redo() }
  }
  return <div className="transcript-editor" onKeyDown={undoKeys}>
    <div className="transcript-toolbar">
      <div className="search-box"><Search size={15}/><input ref={searchRef} aria-label="Search transcript" placeholder="Find in transcript…" value={query} onChange={e => onQuery(e.target.value)} onKeyDown={e => { if (e.key === 'Escape' && query) { e.preventDefault(); onQuery('') } }}/>{query && <button type="button" onClick={() => onQuery('')} aria-label="Clear search"><X size={14}/></button>}</div>
      <div className="toolbar-buttons">
        {editable && <>
          <button type="button" className="icon-button" onClick={transcript.undo} disabled={!transcript.canUndo} aria-label="Undo edit" title="Undo (⌘Z)"><Undo2 size={16}/></button>
          <button type="button" className="icon-button" onClick={transcript.redo} disabled={!transcript.canRedo} aria-label="Redo edit" title="Redo (⇧⌘Z)"><Redo2 size={16}/></button>
          <button type="button" className="icon-button" onClick={() => setReplacing(value => !value)} aria-pressed={replacing} aria-label="Show find and replace" title="Find and replace"><Replace size={16}/></button>
        </>}
        {playable && <button type="button" className="icon-button" onClick={() => setFollow(value => !value)} aria-pressed={follow} aria-label="Follow the audio" title="Scroll to the line being played"><LocateFixed size={16}/></button>}
      </div>
    </div>
    {editable && replacing && <div className="replace-bar" role="group" aria-label="Find and replace"><input aria-label="Replace with" placeholder="Replace with…" value={replaceText} onChange={e => setReplaceText(e.target.value)}/><label className="check-label"><input type="checkbox" checked={matchCase} onChange={e => setMatchCase(e.target.checked)}/><span>Match case</span></label><button type="button" className="button-secondary" disabled={!query.trim()} onClick={replaceAll}>Replace all</button>{replaceCount !== null && <span className="field-hint" role="status">{replaceCount} replaced</span>}</div>}
    {transcript.saveState === 'conflict' && <div className="alert error-alert editor-alert" role="alert"><div><strong>This transcript was changed in another window.</strong><span>Your edits here are not saved yet. Choose which version to keep.</span></div><button type="button" className="button-secondary" onClick={onReload}>Load the other version</button><button type="button" className="button-secondary" onClick={transcript.overwrite}>Keep my edits</button></div>}
    {labels.length > 0 && !busy && <SpeakerNames rows={rows} labels={labels} names={names} unsaved={namesUnsaved} playable={playable} onRename={onRename} onPlay={playAt} voiceJobId={voiceJobId} recognised={recognisedNames}/>}
    <SegmentList numbers={numbers} rows={filtered} lastId={rows[rows.length - 1]?.id} labels={labels} names={names} playingId={playingId} selectedId={selectedId} follow={follow} editable={editable} playable={playable} actions={actions}/>
    <div className="transcript-foot"><span><Check size={14}/> Edits apply to exports{onRestore && <button type="button" className="icon-button icon-only" onClick={onRestore} aria-label="Restore the original" title="Restore the original"><RotateCcw size={14}/></button>}</span>{onRestore && Boolean(vocabularyFixes) && <span className="vocabulary-fixes">{vocabularyFixes === 1 ? '1 fix' : `${vocabularyFixes} fixes`} from your vocabulary applied when transcribed</span>}<span aria-live={/^(failed|gone)$/.test(transcript.saveState) ? 'polite' : 'off'}>{/^(clean|saved)$/.test(transcript.saveState) ? <HardDrive size={14}/> : <CloudOff size={14}/>}{storageText}</span></div>
  </div>
}
