import type { CSSProperties } from 'react'
import { Pause, Play } from 'lucide-react'
import { SPEEDS, type Player } from '@/lib/usePlayer'
import { timecode } from '@/lib/transcript'

export function AudioPlayer({ player, name }: { player: Player; name?: string }) {
  const { currentTime, duration, playing, speed } = player
  return <div className="audio-player">
    <button type="button" className="play-button" onClick={player.toggle} aria-label={playing ? 'Pause' : 'Play'}>{playing ? <Pause size={16} fill="currentColor"/> : <Play size={16} fill="currentColor"/>}</button>
    <div className="audio-track">
      <div className="audio-track-top"><span>{name}</span><span>{timecode(currentTime)} <i>/</i> {timecode(duration)}</span></div>
      <input aria-label="Audio position" aria-valuetext={`${timecode(currentTime)} of ${timecode(duration)}`} className="seekbar" type="range" min="0" max={duration || 100} step="0.1" value={currentTime} onChange={e => player.seek(Number(e.target.value))} style={{ '--seek': `${duration ? currentTime / duration * 100 : 0}%` } as CSSProperties}/>
    </div>
    <select className="speed-select" aria-label="Playback speed" value={speed} onChange={e => player.changeSpeed(Number(e.target.value))}>{SPEEDS.map(value => <option key={value} value={value}>{value}×</option>)}</select>
    <audio ref={player.ref} src={player.src} preload="metadata"/>
  </div>
}
