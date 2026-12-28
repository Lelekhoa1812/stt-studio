// Client-side transcript exports. They mirror backend/exporters.py byte for byte when no speaker is renamed.

export type TranscriptRow = { start: number; end: number; text: string; speaker?: string }
export type SpeakerNames = Record<string, string>

export function speakerDisplayName(speaker: string, names: SpeakerNames = {}): string {
  return names[speaker]?.trim() || speaker
}

type CleanRow = { start: number; end: number; text: string; speaker?: string }

// Python's str.isspace() set, which str.strip() and \s use on the backend. JavaScript's \s and trim() differ
// (they include U+FEFF and omit U+001C to U+001F and U+0085), so the set is spelled out.
const PY_WHITESPACE = '\\t\\n\\v\\f\\r \\x1c-\\x1f\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000'
const PY_STRIP = new RegExp(`^[${PY_WHITESPACE}]+|[${PY_WHITESPACE}]+$`, 'g')
// Mirrors backend/exporters.py _LINE_BREAK: a run containing a line break, with its surrounding whitespace, becomes one space.
const LINE_BREAK = new RegExp(`[${PY_WHITESPACE}]*[\\n\\v\\f\\r\\x1c-\\x1e\\x85\\u2028\\u2029]+[${PY_WHITESPACE}]*`, 'g')

function pyStrip(value: string): string {
  return value.replace(PY_STRIP, '')
}

// Keeps a cue on one line, and keeps '-->' out of it so the timing line is the only one that has it.
function cueText(value: string): string {
  let text = value.replace(LINE_BREAK, ' ')
  while (text.includes('-->')) text = text.split('-->').join('->')
  return text
}

function vttEscape(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function cleanRows(segments: TranscriptRow[], names: SpeakerNames): CleanRow[] {
  return segments.flatMap(row => {
    const text = pyStrip(String(row.text ?? ''))
    if (!text) return []
    const start = Number(row.start) || 0
    return [{
      start,
      end: Math.max(start, Number(row.end) || 0),
      text,
      ...(row.speaker ? { speaker: speakerDisplayName(row.speaker, names) } : {}),
    }]
  })
}

// Mirrors backend/exporters.py: two lines of 42 characters, half that for scripts written without spaces.
const LINE_CHARS = 42, WIDE_LINE_CHARS = 21, CUE_LINES = 2
const UNSPACED = /[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]/
const PY_SPLIT = new RegExp(`[${PY_WHITESPACE}]+`, 'g')
// Python counts characters; .length would count an emoji or a rare ideograph twice.
const chars = (value: string) => [...value].length

function wrap(text: string, width = 0): string[] {
  const unspaced = UNSPACED.test(text)
  const limit = width || (unspaced ? WIDE_LINE_CHARS : LINE_CHARS)
  if (chars(text) <= limit) return [text]
  const lines: string[] = []
  for (const word of text.split(PY_SPLIT).filter(Boolean)) {
    const points = [...word]
    const pieces = unspaced && points.length > limit && UNSPACED.test(word)
      ? Array.from({ length: Math.ceil(points.length / limit) }, (_, i) => points.slice(i * limit, (i + 1) * limit).join(''))
      : [word]
    for (const piece of pieces) {
      const last = lines.length - 1
      if (last >= 0 && chars(lines[last]) + 1 + chars(piece) <= limit) lines[last] += ` ${piece}`
      else lines.push(piece)
    }
  }
  return lines
}

// When the last cue would hold only a few words, the narrowest lines that give the same number of lines.
function even(text: string, lines: string[]): string[] {
  const limit = UNSPACED.test(text) ? WIDE_LINE_CHARS : LINE_CHARS
  if (lines.length <= CUE_LINES || lines.length % CUE_LINES !== 1 || chars(lines[lines.length - 1]) >= Math.floor(limit / 2)) return lines
  for (let width = Math.ceil(lines.reduce((sum, line) => sum + chars(line), 0) / lines.length); width < limit; width++) {
    const narrower = wrap(text, width)
    if (narrower.length === lines.length) return narrower
  }
  return lines
}

const MIN_CUE_SECONDS = 0.3

// No cue is shorter than MIN_CUE_SECONDS, and a speaker prefix is never a cue on its own. `text` follows the prefix.
function cues(text: string, start: number, end: number, prefix = '', shareTime = true): { start: number; end: number; lines: string[] }[] {
  const dense = (value: string) => chars(value.split(PY_SPLIT).join(''))
  const whole = prefix ? `${prefix} ${text}` : text
  let lines = wrap(whole)
  lines = prefix && dense(lines.slice(0, CUE_LINES).join('')) <= dense(prefix) ? [prefix, ...wrap(text)] : even(whole, lines)
  if (!shareTime) return [{ start, end, lines }]
  let groups = Array.from({ length: Math.ceil(lines.length / CUE_LINES) }, (_, i) => lines.slice(i * CUE_LINES, (i + 1) * CUE_LINES))
  if (groups.length < 2 || end <= start) return groups.map(group => ({ start, end, lines: group }))
  const count = Math.max(1, Math.floor((end - start) / MIN_CUE_SECONDS + 1e-9))
  if (count < groups.length) {
    const at = (i: number) => Math.floor(lines.length * i / count)
    groups = Array.from({ length: count }, (_, i) => lines.slice(at(i), at(i + 1)))
  }
  const size = (group: string[]) => group.reduce((sum, line) => sum + chars(line), 0)
  const total = groups.reduce((sum, group) => sum + size(group), 0)
  let done = 0, begins = start
  return groups.map((group, index) => {
    done += size(group)
    let until = end
    if (done !== total) {
      const share = start + (end - start) * done / total
      until = Math.min(Math.max(share, begins + MIN_CUE_SECONDS), end - MIN_CUE_SECONDS * (groups.length - 1 - index))
    }
    const cue = { start: begins, end: until, lines: group }
    begins = until
    return cue
  })
}

// Python's round() uses half-to-even, so exact half milliseconds must round the same way.
function roundHalfEven(value: number): number {
  const floor = Math.floor(value)
  const fraction = value - floor
  if (fraction < 0.5) return floor
  if (fraction > 0.5) return floor + 1
  return floor % 2 === 0 ? floor : floor + 1
}

const pad = (value: number, width: number) => String(value).padStart(width, '0')

function clock(seconds: number, separator: ',' | '.'): string {
  const total = roundHalfEven(Math.max(0, Number(seconds) || 0) * 1000)
  const hours = Math.floor(total / 3_600_000)
  const minutes = Math.floor(total / 60_000) % 60
  const secs = Math.floor(total / 1000) % 60
  const millis = total % 1000
  return `${pad(hours, 2)}:${pad(minutes, 2)}:${pad(secs, 2)}${separator}${pad(millis, 3)}`
}

// Python writes floats as 2.0 and 1e-05, which JSON.stringify would render as 2 and 0.00001.
function pythonFloat(value: number): string {
  if (Number.isFinite(value) && value !== 0 && (Math.abs(value) < 1e-4 || Math.abs(value) >= 1e16)) {
    const [mantissa, exponent] = value.toExponential().split('e')
    const sign = exponent.startsWith('-') ? '-' : '+'
    return `${mantissa}e${sign}${exponent.replace(/^[+-]/, '').padStart(2, '0')}`
  }
  const text = String(value)
  return /[.e]/.test(text) ? text : `${text}.0`
}

export function toTxt(segments: TranscriptRow[], names: SpeakerNames = {}): string {
  const rows = cleanRows(segments, names)
  if (!rows.length) return ''
  return rows.map(row => (row.speaker ? `${row.speaker}: ${row.text}` : row.text)).join('\n') + '\n'
}

export function toSrt(segments: TranscriptRow[], names: SpeakerNames = {}, approximateTimes = false): string {
  return cleanRows(segments, names)
    .flatMap(row => cues(cueText(row.text), row.start, row.end, row.speaker ? cueText(`${row.speaker}:`) : '', !approximateTimes))
    .map((cue, index) => `${index + 1}\n${clock(cue.start, ',')} --> ${clock(cue.end, ',')}\n${cue.lines.join('\n')}\n`)
    .join('\n')
}

export function toVtt(segments: TranscriptRow[], names: SpeakerNames = {}, approximateTimes = false): string {
  const blocks = cleanRows(segments, names).flatMap(row => {
    const voice = row.speaker ? `<v ${vttEscape(cueText(row.speaker))}>` : ''
    return cues(cueText(row.text), row.start, row.end, '', !approximateTimes).map(cue => {
      const body = cue.lines.map(vttEscape).join('\n')
      return `${clock(cue.start, '.')} --> ${clock(cue.end, '.')}\n${voice ? `${voice}${body}</v>` : body}\n`
    })
  })
  return ['WEBVTT\n', ...blocks].join('\n')
}

export function toJson(segments: TranscriptRow[], names: SpeakerNames = {}): string {
  const rows = cleanRows(segments, names)
  if (!rows.length) return '[]\n'
  const objects = rows.map(row => {
    const fields = [`"start": ${pythonFloat(row.start)}`, `"end": ${pythonFloat(row.end)}`, `"text": ${JSON.stringify(row.text)}`]
    if (row.speaker) fields.push(`"speaker": ${JSON.stringify(row.speaker)}`)
    return `  {\n${fields.map(field => `    ${field}`).join(',\n')}\n  }`
  })
  return `[\n${objects.join(',\n')}\n]\n`
}
