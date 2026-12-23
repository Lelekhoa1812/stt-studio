import { Activity, AudioLines, History, ShieldCheck } from 'lucide-react'
import { cn } from '@/lib/utils'

type Props = { historyOpen: boolean; onView: (history: boolean) => void; health: 'checking' | 'online' | 'offline'; onReconnect: () => void }

export function Sidebar({ historyOpen, onView, health, onReconnect }: Props) {
  const engineText = health==='online'?'Local engine ready':health==='offline'?'Engine offline':'Connecting to engine…'
  return <aside className="sidebar">
    <div className="brand"><div className="brand-mark"><AudioLines size={21}/></div><div><strong>STT Studio</strong><span>Local transcription</span></div></div>
    <nav aria-label="Main">
      <button type="button" className={cn('nav-item',!historyOpen&&'active')} aria-label="Workspace" aria-current={historyOpen?undefined:'page'} onClick={()=>onView(false)}>
        <AudioLines size={17}/><span>Workspace</span>
      </button>
      <button type="button" className={cn('nav-item',historyOpen&&'active')} aria-label="History" aria-current={historyOpen?'page':undefined} onClick={()=>onView(true)}>
        <History size={17}/><span>History</span>
      </button>
    </nav>
    <div className="sidebar-bottom">
      <div className="privacy-card">
        <div className="privacy-icon"><ShieldCheck size={17}/></div>
        <div><strong>Private by design</strong><p>Audio stays on your Mac. Transcript text leaves only when you choose an AI mode.</p></div>
      </div>
      <div className="service-row">
        <span className={cn('status-led',health==='online'&&'is-online',health==='checking'&&'is-checking',health==='offline'&&'is-offline')}/>
        <span className="service-text" aria-live="polite">{engineText}</span>
        <button className="icon-button micro" onClick={onReconnect} aria-label="Reconnect to local engine" title="Reconnect to local engine"><Activity size={14}/></button>
      </div>
    </div>
  </aside>
}
