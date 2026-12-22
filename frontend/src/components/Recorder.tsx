import { useEffect, useRef, useState } from 'react'
import { Mic2, Square } from 'lucide-react'
import { timecode } from '@/lib/transcript'

const TYPES: Array<[string, string]> = [['audio/webm;codecs=opus', 'webm'], ['audio/mp4', 'm4a'], ['audio/ogg;codecs=opus', 'ogg']]

function micError(error: unknown): string {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError') return 'Microphone access is blocked. Allow it for this page in the browser’s site settings, then try again.'
  if (name === 'NotFoundError') return 'No microphone was found. Connect one, then try again.'
  if (name === 'NotReadableError') return 'The microphone is in use by another app. Close that app, then try again.'
  return 'Recording could not start in this browser. Record in another app and add the file instead.'
}

function recordingName(extension: string): string {
  const now = new Date(), two = (n: number) => String(n).padStart(2, '0')
  return `Recording ${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())} ${two(now.getHours())}.${two(now.getMinutes())}.${extension}`
}

/** Records the microphone into a file that is handled exactly like a chosen one. Nothing leaves the browser until it is transcribed. */
export function Recorder({ disabled, onRecorded, onError, onActiveChange }: { disabled: boolean; onRecorded: (file: File) => void; onError: (message: string) => void; onActiveChange: (active: boolean) => void }) {
  const recorder = useRef<MediaRecorder | null>(null)
  // A recording can run for an hour, so it must end in the page as it is then, not as it was at the start.
  const callbacks = useRef({ onRecorded, onError })
  callbacks.current = { onRecorded, onError }
  const [state, setState] = useState<'idle' | 'starting' | 'recording'>('idle')
  const [seconds, setSeconds] = useState(0)
  useEffect(() => { onActiveChange(state !== 'idle') }, [state])
  useEffect(() => {
    if (state !== 'recording') return
    const began = Date.now()
    const timer = window.setInterval(() => setSeconds((Date.now() - began) / 1000), 250)
    // A reload would drop the recording, so ask first.
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => { window.clearInterval(timer); window.removeEventListener('beforeunload', warn) }
  }, [state])
  useEffect(() => () => recorder.current?.stream.getTracks().forEach(track => track.stop()), [])

  if (typeof MediaRecorder === 'undefined' || !navigator.mediaDevices?.getUserMedia) return null

  const start = async () => {
    setState('starting'); setSeconds(0)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const [type, extension] = TYPES.find(([value]) => MediaRecorder.isTypeSupported(value)) ?? ['', 'webm']
      const active = new MediaRecorder(stream, type ? { mimeType: type } : undefined)
      const parts: Blob[] = []
      active.ondataavailable = event => { if (event.data.size) parts.push(event.data) }
      // Also runs when the microphone is unplugged, so what was recorded until then is kept.
      active.onstop = () => {
        stream.getTracks().forEach(track => track.stop())
        recorder.current = null; setState('idle')
        const blob = new Blob(parts, { type: (type || 'audio/webm').split(';')[0] })
        if (blob.size) callbacks.current.onRecorded(new File([blob], recordingName(extension), { type: blob.type }))
        else callbacks.current.onError('The recording is empty. Check the microphone, then try again.')
      }
      recorder.current = active
      active.start(1000)
      setState('recording')
    } catch (error) { setState('idle'); onError(micError(error)) }
  }

  return state === 'recording'
    ? <div className="recorder is-recording"><span className="record-dot" aria-hidden="true"/><span role="status">Recording</span><span className="record-time">{timecode(seconds)}</span><button type="button" className="button-secondary" onClick={() => recorder.current?.stop()}><Square size={13} fill="currentColor"/> Stop recording</button></div>
    : <div className="recorder"><button id="record-button" type="button" className="button-secondary" onClick={() => void start()} disabled={disabled || state === 'starting'}><Mic2 size={15}/> {state === 'starting' ? 'Waiting for the microphone…' : 'Record with the microphone'}</button></div>
}
