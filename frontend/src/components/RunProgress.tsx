import { LoaderCircle, X } from 'lucide-react'
import { SpeakerTag } from '@/components/SegmentList'
import { timecode } from '@/lib/transcript'
import { useElapsed } from '@/lib/useElapsed'
import type { RunControl } from '@/lib/useRunControl'

type Props = {
  control: RunControl; filename?: string; names: Record<string, string>; cancelRequested: boolean; thenFocus: (from: Element, to: string) => void
}

/** The progress card and the read-only partial transcript of a running job. */
export function RunProgress({ control, filename, names, cancelRequested, thenFocus }: Props) {
  const { progress, statusLine, partialRows, cancelJob } = control
  const elapsed = useElapsed(true)
  const partialLabels = [...new Set(partialRows.flatMap(s => s.speaker ? [s.speaker] : []))]
  return <>
    <div className="progress-card">
      <div className="progress-top">
        <div className="progress-status"><LoaderCircle size={15} className="spin"/><span>{statusLine}</span></div>{progress!==null&&<strong>{progress}%</strong>}
      </div>
      {progress!==null?<div className="progress-bar"><span style={{width:`${progress}%`}}/></div>:<div className="progress-bar indeterminate"><span/></div>}
      <div className="progress-bottom"><span>{filename}</span><span>{elapsed}s elapsed</span><span>{progress===null?'Progress details unavailable':'You can reload this page; the run continues'}</span></div>
      <div className="progress-actions">
        <button className="button-secondary" onClick={e=>{thenFocus(e.currentTarget,'run-button');void cancelJob()}} disabled={cancelRequested}>
          <X size={13}/> {cancelRequested?'Cancelling…':'Cancel transcription'}
        </button>
      </div>
    </div>
    {partialRows.length>0&&<div className="partial-transcript" aria-live="polite">
      <div className="partial-head">Live partial transcript · read-only until the job finishes, then speaker names can be added</div>
      {partialRows.map((s,i)=><div className="partial-row" key={i}>
        <span className="partial-time">{timecode(s.start)}</span><p><SpeakerTag speaker={s.speaker} labels={partialLabels} names={names}/><bdi>{s.text}</bdi></p>
      </div>)}
    </div>}
  </>
}
