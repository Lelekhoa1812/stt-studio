/** 16 kHz mono 16-bit WAV from recorded samples, the form the engine reads live captions in. */
export const CAPTION_RATE = 16_000

export function downsample(chunks: Float32Array[], fromRate: number, toRate = CAPTION_RATE): Float32Array {
  const input = new Float32Array(chunks.reduce((sum, chunk) => sum + chunk.length, 0))
  chunks.reduce((at, chunk) => { input.set(chunk, at); return at + chunk.length }, 0)
  const step = fromRate / toRate
  if (step <= 1) return input
  const output = new Float32Array(Math.floor(input.length / step))
  // Averaging each span is enough of a low-pass filter for speech.
  for (let i = 0; i < output.length; i++) {
    const from = Math.floor(i * step), to = Math.min(input.length, Math.floor((i + 1) * step))
    let sum = 0
    for (let at = from; at < to; at++) sum += input[at]
    output[i] = sum / Math.max(1, to - from)
  }
  return output
}

export function encodeWav(samples: Float32Array, rate = CAPTION_RATE): Blob {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2))
  const text = (at: number, value: string) => [...value].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)))
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE'); text(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true)
  text(36, 'data'); view.setUint32(40, samples.length * 2, true)
  samples.forEach((sample, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, sample)) * 0x7fff, true))
  return new Blob([view], { type: 'audio/wav' })
}
