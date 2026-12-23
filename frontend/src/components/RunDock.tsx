import type { ReactNode } from 'react'
import { Activity, LoaderCircle, Mic2, ShieldCheck } from 'lucide-react'

type Props = { messages: ReactNode; pollingPaused: boolean; busy: boolean; engineBusy: boolean; locked: boolean; hasFile: boolean; onRun: () => void }

export function RunDock({ messages, pollingPaused, busy, engineBusy, locked, hasFile, onRun }: Props) {
  return <div className="run-dock">
    {messages}
    <div className="run-row">
      <div className="run-note"><ShieldCheck size={15}/><span>Processing happens entirely on this device</span></div>
      <button id="run-button" className="button-primary" onClick={onRun}
        /* aria-disabled while a run goes on, so the button keeps the keyboard focus */ aria-disabled={!pollingPaused&&(busy||engineBusy)}
        disabled={!pollingPaused&&!busy&&!engineBusy&&(locked||!hasFile)}
        title={engineBusy&&!pollingPaused?'The engine is busy with other jobs. Wait until a slot is free.':undefined}>
        {pollingPaused?<Activity size={16}/>:busy?<LoaderCircle size={16} className="spin"/>:<Mic2 size={16}/>}
        {pollingPaused?'Retry status check':busy?'Transcribing…':engineBusy?'Engine busy':'Transcribe audio'}
        {!busy&&!pollingPaused&&!engineBusy&&<span className="shortcut">⌘ ↵</span>}
      </button>
    </div>
  </div>
}
