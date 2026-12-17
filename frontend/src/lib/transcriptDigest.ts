// Mirrors backend/transcript_digest.py. Both sides must produce the same string for the same transcript,
// so a saved AI result can be checked against the transcript on screen after a reload.
// FNV-1a 32-bit over the UTF-8 bytes of the speaker/text pairs, plus the byte length. A staleness hint only.
type DigestRow = { speaker?: string | null; text?: string | null }

export function transcriptDigest(rows: DigestRow[]): string {
  const bytes = new TextEncoder().encode(rows.map(row => `${row.speaker ?? ''}\u001f${row.text ?? ''}`).join('\u001e'))
  let hash = 0x811c9dc5
  for (const byte of bytes) hash = Math.imul(hash ^ byte, 0x01000193) >>> 0
  return `${hash.toString(16).padStart(8, '0')}-${bytes.length}`
}
