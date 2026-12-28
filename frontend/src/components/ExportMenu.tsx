import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Captions, ChevronDown, Download, FileJson2, FileText } from 'lucide-react'
import { responseError, saveBlob, sendJson } from '@/lib/api'
import { toStored, untimed, type Segment } from '@/lib/transcript'
import { speakerDisplayName, toJson, toSrt, toTxt, toVtt, type SpeakerNames } from '@/lib/transcriptExport'

const FORMATS = [
  { type: 'txt', label: 'Plain text (.txt)', icon: <FileText size={15}/>, mime: 'text/plain', render: toTxt },
  { type: 'docx', label: 'Word document (.docx)', icon: <FileText size={15}/> },
  { type: 'md', label: 'Markdown (.md)', icon: <FileText size={15}/> },
  { type: 'srt', label: 'SubRip captions (.srt)', icon: <Captions size={15}/>, mime: 'application/x-subrip', render: toSrt },
  { type: 'vtt', label: 'WebVTT captions (.vtt)', icon: <Captions size={15}/>, mime: 'text/vtt', render: toVtt },
  { type: 'json', label: 'Segment data (.json)', icon: <FileJson2 size={15}/>, mime: 'application/json', render: toJson },
]

export function ExportMenu({ rows, names, filename, cancelled, approximateTimes, onError }: { rows: Segment[]; names: SpeakerNames; filename?: string; cancelled: boolean; approximateTimes?: boolean; onError: (error: unknown) => void }) {
  const [open, setOpen] = useState(false)
  const wrap = useRef<HTMLDivElement>(null), trigger = useRef<HTMLButtonElement>(null)
  const items = () => Array.from(wrap.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
  useEffect(() => {
    if (!open) return
    items()[0]?.focus()
    const outside = (event: PointerEvent) => { if (!wrap.current?.contains(event.target as Node)) setOpen(false) }
    window.addEventListener('pointerdown', outside)
    return () => window.removeEventListener('pointerdown', outside)
  }, [open])
  const close = () => { setOpen(false); trigger.current?.focus() }
  const onKeyDown = (event: KeyboardEvent) => {
    if (!open) return
    const list = items(), at = list.indexOf(document.activeElement as HTMLElement)
    const target = { ArrowDown: (at + 1) % list.length, ArrowUp: (at - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[event.key]
    if (target !== undefined) { event.preventDefault(); event.stopPropagation(); list[target].focus() }
    else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
    else if (event.key === 'Tab') setOpen(false)
  }
  const save = async ({ type, mime, render }: typeof FORMATS[number]) => {
    close()
    const title = filename?.replace(/\.[^.]+$/, '') || 'transcript'
    try {
      if (render) return saveBlob(new Blob([render(rows, names, approximateTimes)], { type: mime }), `${title}.${type}`)
      // Word and Markdown are laid out by the local engine, so the web app, the API and the command line give the same file.
      const segments = toStored(rows).map(row => row.speaker ? { ...row, speaker: speakerDisplayName(row.speaker, names) } : row)
      const response = await fetch('/api/render', sendJson('POST', { format: type, title: title.slice(0, 255), segments, cancelled }))
      if (!response.ok) throw await responseError(response)
      saveBlob(await response.blob(), `${title}.${type}`)
    } catch (error) { onError(error) }
  }
  return <div className="export-wrap" ref={wrap} onKeyDown={onKeyDown}>
    <button ref={trigger} type="button" className="export-button" disabled={!rows.length} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(value => !value)}><Download size={15}/> Export <ChevronDown size={14}/></button>
    {open && <div className="export-menu" role="menu">{FORMATS.filter(format => !untimed(rows) || (format.type !== 'srt' && format.type !== 'vtt')).map(format => <button key={format.type} type="button" role="menuitem" tabIndex={-1} onClick={() => void save(format)}>{format.icon} {format.label}</button>)}</div>}
  </div>
}
