import { useEffect, useRef, useState } from 'react'
import { responseError } from '@/lib/api'
import { readableError } from '@/lib/errors'
import { downsample, encodeWav } from '@/lib/wav'

export type CaptionSettings = { model: string; modelName: string; runtime: string; compute: string; language: string; needsDownload: boolean }
type Reply = { segments: Array<{ start: number; end: number; text: string }>; approximate_times?: boolean }

const EVERY_MS = 4000
const COMMIT_AFTER = 15  // seconds of audio before the earlier lines are kept and their sound is let go
const FORCE_AFTER = 45   // one unbroken line this long is kept as it is
const MAX_SEND = 55

type Capture = { chunks: Float32Array[]; start: number; length: number; rate: number; sent: number; request?: AbortController; stop: () => void }

/** A rough preview of the words while the microphone records. It reads the same stream as the recorder and saves nothing. */
export function useCaptions(stream: MediaStream | null, enabled: boolean, settings: CaptionSettings) {
  const [lines, setLines] = useState<string[]>([]), [latest, setLatest] = useState('')
  const [status, setStatus] = useState(''), [error, setError] = useState('')
  const [approximateTimes, setApproximateTimes] = useState(false)
  const current = useRef(settings)
  current.current = settings

  useEffect(() => {
    setLines([]); setLatest(''); setError(''); setStatus(''); setApproximateTimes(false)
    if (!stream || !enabled) return
    let context: AudioContext, source: MediaStreamAudioSourceNode, processor: ScriptProcessorNode
    try {
      context = new AudioContext()
      source = context.createMediaStreamSource(stream)
      processor = context.createScriptProcessor(4096, 1, 1)
    } catch { setError('This browser cannot read the microphone for captions.'); return }
    // `start` and `length` count samples from the beginning; `start` is the first one still held.
    const capture: Capture = { chunks: [], start: 0, length: 0, rate: context.sampleRate, sent: 0, stop: () => {} }
    const dropBefore = (at: number) => {
      while (capture.chunks.length && capture.start < at) {
        const first = capture.chunks[0], extra = at - capture.start
        if (extra >= first.length) { capture.chunks.shift(); capture.start += first.length }
        else { capture.chunks[0] = first.subarray(extra); capture.start = at }
      }
    }
    processor.onaudioprocess = event => {
      const chunk = new Float32Array(event.inputBuffer.getChannelData(0))
      capture.chunks.push(chunk); capture.length += chunk.length
      // Only the newest stretch is ever sent, however long captions have been paused.
      dropBefore(capture.length - MAX_SEND * capture.rate)
    }
    source.connect(processor); processor.connect(context.destination)  // the output stays silent
    void context.resume().catch(() => {})
    setStatus('Listening…')

    let stopped = false
    const release = () => {
      window.clearInterval(timer)
      processor.onaudioprocess = null; source.disconnect(); processor.disconnect()
      capture.chunks = []
      if (context.state !== 'closed') void context.close().catch(() => {})
    }
    const send = async () => {
      const held = capture.length - capture.start
      if (capture.request || held < capture.rate || capture.length === capture.sent) return
      const from = capture.start, seconds = held / capture.rate, now = current.current
      const body = new FormData()
      body.append('file', encodeWav(downsample(capture.chunks, capture.rate)), 'caption.wav')
      body.append('model', now.model); body.append('compute_type', now.compute); body.append('runtime', now.runtime)
      if (now.language !== 'auto') body.append('language', now.language)
      const request = capture.request = new AbortController()
      capture.sent = capture.length
      setStatus(now.needsDownload ? 'Listening… the first caption waits for the model to download.' : 'Listening…')
      try {
        // No time limit: the first caption may wait for the model.
        const response = await fetch('/api/live', { method: 'POST', body, signal: request.signal })
        if (response.status === 429) { setStatus('Paused while another transcription runs.'); capture.sent = 0; return }
        if (!response.ok) throw await responseError(response)
        const reply = (await response.json()) as Reply
        const rows = reply.segments.filter(row => row.text.trim())
        if (stopped) return
        setApproximateTimes(reply.approximate_times === true)
        const texts = rows.map(row => row.text.trim()), at = (time: number) => from + Math.round(Math.min(time, seconds) * capture.rate)
        let kept = 0
        if (seconds > COMMIT_AFTER && rows.length > 1) { kept = rows.length - 1; dropBefore(at(rows[kept - 1].end)) }
        else if (seconds > FORCE_AFTER && rows.length === 1) { kept = 1; dropBefore(at(seconds)) }
        else if (seconds > COMMIT_AFTER && !rows.length) dropBefore(at(seconds - 2))  // silence
        if (kept) setLines(list => [...list, ...texts.slice(0, kept)])
        setLatest(texts.slice(kept).join(' '))
        setStatus('Listening…')
      } catch (e) {
        if (stopped) return
        setError(readableError(e)); setStatus('Captions stopped. The recording carries on.')
        stopped = true; release()
      } finally { if (capture.request === request) capture.request = undefined }
    }
    const timer = window.setInterval(() => void send(), EVERY_MS)
    return () => { const running = !stopped; stopped = true; capture.request?.abort(); if (running) release() }
  }, [stream, enabled])

  return { lines, latest, status, error, approximateTimes }
}
