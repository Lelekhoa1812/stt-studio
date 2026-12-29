import type { ChangeEvent } from 'react'
import { Download, FileAudio2, Upload, X } from 'lucide-react'
import { AudioPlayer } from '@/components/AudioPlayer'
import { Recorder } from '@/components/Recorder'
import { Waveform } from '@/components/Waveform'
import { saveBlob } from '@/lib/api'
import { fileAcceptAttribute, type MediaCaps } from '@/lib/mediaAccept'
import type { Segment } from '@/lib/transcript'
import type { usePlayer } from '@/lib/usePlayer'
import type { SourceFile } from '@/lib/useSourceFile'
import type { CaptionSettings } from '@/lib/useCaptions'
import { cn } from '@/lib/utils'

function fmtBytes(n: number) { if (n < 1024 ** 2) return `${Math.round(n / 1024)} KB`; return `${(n / 1024 ** 2).toFixed(1)} MB` }

type Props = {
  source: SourceFile; isProcessing: boolean; mediaCaps: MediaCaps | null; player: ReturnType<typeof usePlayer>; filename?: string; segments: Segment[]
  captions: CaptionSettings; onError: (message: string) => void; thenFocus: (from: Element, to: string) => void
}

/** The dropzone, the recorder and the player for the workspace audio. */
export function SourcePanel({ source, isProcessing, mediaCaps, player, filename, segments, captions, onError, thenFocus }: Props) {
  const { inputRef, file, dragging, setDragging, locked, heldRecording } = source
  return <div className="panel source-panel">
    <div className="panel-heading">
      <div className="step-icon"><FileAudio2 size={14}/></div><div><h2>Choose an audio file</h2><p>Drop it in, browse your Mac, or record now.</p></div>
    </div>
    <div className={cn('dropzone',dragging&&'dragging',file&&'has-file',isProcessing&&'locked')} aria-disabled={isProcessing} onDrop={source.onDrop}
      onDragOver={e=>{e.preventDefault();if(!locked)setDragging(true)}} onDragLeave={()=>setDragging(false)}>
      <input ref={inputRef} type="file" accept={fileAcceptAttribute(mediaCaps)}
        onChange={(e:ChangeEvent<HTMLInputElement>)=>{source.selectFile(e.target.files?.[0]);e.target.value=''}} hidden disabled={locked}/>
      {file ? <>
        <div className="file-type-icon"><FileAudio2 size={23}/></div>
        <div className="file-copy">
          <strong title={file.name}>{file.name}</strong><span>{fmtBytes(file.size)} <i/> {isProcessing?'Transcription in progress':'Ready to transcribe'}</span>
        </div>
        <button className="icon-button" disabled={locked} onClick={source.requestRemoveFile} aria-label="Remove selected audio"><X size={17}/></button>
      </> : <>
        <div className="upload-icon"><Upload size={20}/></div>
        <div className="drop-copy">
          <strong>Drop audio file here</strong>
          <span>or <button className="text-button" onClick={()=>inputRef.current?.click()} disabled={locked}>browse files</button></span>
          <span className="formats">WAV, MP3, M4A, FLAC, OGG and most video files</span>
        </div>
      </>}
    </div>
    <Recorder disabled={isProcessing||Boolean(heldRecording)} captions={captions} onRecorded={source.addRecording} onError={onError} onActiveChange={source.setRecording}/>
    {heldRecording&&<div className="alert held-recording" role="group" aria-label="Unused recording">
      <div><strong>Recording not used yet</strong><span>{heldRecording.name}</span><span>Use or discard it before recording again.</span></div>
      <button type="button" className="button-secondary" onClick={()=>source.selectFile(heldRecording)} disabled={locked}>Use it</button>
      <button type="button" className="button-secondary icon-only" onClick={()=>saveBlob(heldRecording,heldRecording.name)} aria-label="Download" title="Download the recording"><Download size={15}/></button>
      <button type="button" className="button-secondary" onClick={e=>{thenFocus(e.currentTarget,'record-button');source.setHeldRecording(null)}}>Discard</button>
    </div>}
    {player.src&&<AudioPlayer player={player} name={filename}/>}
    {source.audioUrl&&file&&<Waveform file={file} segments={segments} duration={player.duration} currentTime={player.currentTime} onSeek={player.seek}/>}
  </div>
}
