import { useCallback, useEffect, useRef, useState } from 'react'

export const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2]

/** State and controls for one <audio> element. The element stays the source of truth; this mirrors it. */
export function usePlayer(src: string) {
  const ref = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [speed, setSpeed] = useState(1)
  const speedRef = useRef(speed)

  useEffect(() => {
    const audio = ref.current
    setPlaying(false); setCurrentTime(0); setDuration(0)
    if (!audio || !src) return
    // A browser recording has no length in its header. Seeking far past the end makes the browser work it out.
    let measuring = false
    const readLength = () => {
      if (Number.isFinite(audio.duration)) {
        setDuration(audio.duration)
        if (measuring) { measuring = false; audio.currentTime = 0 }
      } else if (!measuring && audio.readyState >= 1) { measuring = true; audio.currentTime = 1e9 }
    }
    const loaded = () => { audio.playbackRate = speedRef.current; readLength() }
    const events: Array<[string, () => void]> = [
      ['timeupdate', () => { if (!measuring) setCurrentTime(audio.currentTime) }],
      ['play', () => setPlaying(true)], ['pause', () => setPlaying(false)], ['ended', () => setPlaying(false)],
      ['loadedmetadata', loaded], ['durationchange', readLength],
    ]
    events.forEach(([name, listener]) => audio.addEventListener(name, listener))
    if (audio.readyState >= 1) loaded()
    return () => events.forEach(([name, listener]) => audio.removeEventListener(name, listener))
  }, [src])

  const start = useCallback(() => { ref.current?.play().catch(() => {}) }, [])
  const seek = useCallback((time: number) => { if (!ref.current) return; ref.current.currentTime = time; setCurrentTime(time) }, [])
  const playAt = useCallback((time: number) => { seek(time); start() }, [seek, start])
  const pause = useCallback(() => ref.current?.pause(), [])
  const toggle = useCallback(() => { if (ref.current?.paused) start(); else pause() }, [start, pause])
  const changeSpeed = useCallback((value: number) => { speedRef.current = value; setSpeed(value); if (ref.current) ref.current.playbackRate = value }, [])
  return { ref, src, playing, currentTime, duration, speed, seek, playAt, pause, toggle, changeSpeed }
}

export type Player = ReturnType<typeof usePlayer>
