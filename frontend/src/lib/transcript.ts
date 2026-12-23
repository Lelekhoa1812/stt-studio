// The transcript as the editor holds it, and the edits that change more than one line.

export type Segment = { id: string; start: number; end: number; text: string; speaker?: string; overlap?: boolean; avg_logprob?: number; no_speech_prob?: number; unsure?: string[] }

const EXTRA_NUMBERS = ['avg_logprob', 'no_speech_prob'] as const

export function normalizeSegments(raw: unknown): Segment[] {
  if (!Array.isArray(raw)) return []
  return raw.map((item: any, i) => ({
    id: String(i),
    start: Number(item.start ?? item.start_time ?? 0),
    end: Number(item.end ?? item.end_time ?? 0),
    text: String(item.text ?? ''),
    ...(item.speaker ? { speaker: String(item.speaker) } : {}),
    ...(typeof item.overlap === 'boolean' ? { overlap: item.overlap } : {}),
    ...(Array.isArray(item.unsure) && item.unsure.length ? { unsure: item.unsure.filter((word: unknown) => typeof word === 'string' && word) } : {}),
    ...Object.fromEntries(EXTRA_NUMBERS.filter(key => typeof item[key] === 'number').map(key => [key, item[key]])),
  }))
}

// What the engine stores: everything except the editor's own row ids.
export const toStored = (rows: Segment[]) => rows.map(({ id: _id, ...row }) => row)

export function sameTranscript(a: Segment[], b: Segment[]): boolean {
  return a === b || (a.length === b.length && a.every((row, i) => row.text === b[i].text && row.start === b[i].start && row.end === b[i].end && row.speaker === b[i].speaker))
}

/** Imported from plain text: no row has a time, so none is shown. */
export const untimed = (rows: Array<{ end: number }>) => rows.length > 0 && !rows.some(row => row.end > 0)

export function timecode(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds || 0))
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map(part => String(part).padStart(2, '0')).join(':')
}

let created = 0
const newId = () => `new-${++created}`

// The caret, unless it sits at either end of the line. Then the space nearest the middle, so a split always does something.
function splitPoint(text: string, caret: number): number {
  if (text.slice(0, caret).trim() && text.slice(caret).trim()) return caret
  const middle = text.length / 2
  const spaces = [...text.matchAll(/\s+/g)].map(match => match.index).filter(index => text.slice(0, index).trim() && text.slice(index).trim())
  return spaces.sort((a, b) => Math.abs(a - middle) - Math.abs(b - middle))[0] ?? -1
}

// The time of the cut is estimated from its position in the text, because the engine only times whole segments.
export function splitSegment(rows: Segment[], id: string, caret: number): Segment[] {
  const index = rows.findIndex(row => row.id === id)
  const row = rows[index]
  const at = row ? splitPoint(row.text, caret) : -1
  if (at < 0) return rows
  const cut = Math.round((row.start + (row.end - row.start) * (at / row.text.length)) * 1000) / 1000
  const first = { ...row, end: cut, text: row.text.slice(0, at).trimEnd() }
  const second = { ...row, id: newId(), start: cut, text: row.text.slice(at).trimStart() }
  return [...rows.slice(0, index), first, second, ...rows.slice(index + 1)]
}

export function mergeWithNext(rows: Segment[], id: string): Segment[] {
  const index = rows.findIndex(row => row.id === id)
  const row = rows[index], next = rows[index + 1]
  if (!row || !next) return rows
  const { avg_logprob: _a, no_speech_prob: _b, ...kept } = row  // the scores described the unmerged line
  const unsure = [...new Set([...(row.unsure ?? []), ...(next.unsure ?? [])])].slice(0, 500)
  const merged: Segment = { ...kept, ...(unsure.length ? { unsure } : {}), end: Math.max(row.end, next.end), text: [row.text.trim(), next.text.trim()].filter(Boolean).join(' ') }
  return [...rows.slice(0, index), merged, ...rows.slice(index + 2)]
}

// Scripts written without spaces have no word edges to look for.
const UNSPACED = /[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]/

/** Where `word` still stands in `text` as a whole word, or -1 once it has been changed. */
export function wordIndex(text: string, word: string): number {
  if (UNSPACED.test(word)) return text.indexOf(word)
  const literal = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(`(?<![\\p{L}\\p{N}])${literal}(?![\\p{L}\\p{N}])`, 'iu').exec(text)?.index ?? -1
}
