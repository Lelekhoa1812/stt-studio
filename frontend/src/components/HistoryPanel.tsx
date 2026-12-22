import { type ReactNode, useEffect, useRef, useState } from 'react'
import { AudioLines, Check, History, LoaderCircle, Search, Trash2, X, HardDrive } from 'lucide-react'
import { Modal } from '@/components/Modal'
import { readableError } from '@/lib/errors'
import { api as request } from '@/lib/api'
import { languageName } from '@/lib/languages'
import { timecode } from '@/lib/transcript'

type HistoryItem = { id: string; status: string; created_at: number; model: string; language: string | null; filename: string | null; batch_id: string | null; info: Record<string, unknown> | null; task?: string; edited_at?: number | null; has_audio?: boolean; match?: { start: number; text: string } | null }
type StorageSummary = { jobs: number; batches: number; bytes: number; audio_files?: number; audio_bytes?: number; free_bytes?: number | null }
type HistoryPage = { jobs: HistoryItem[]; total: number }

const PAGE_SIZE = 50
const STATUS_LABEL: Record<string, string> = { queued: 'Queued', running: 'Running', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled' }
const OFFLINE_MESSAGE = 'The local engine is offline, so saved transcripts cannot be read. Start the local service, then reconnect from the sidebar.'

function statusOf(error: unknown) {
  return (error as { status?: number }).status
}

const GB = 1024 ** 3, MUCH_AUDIO = 5 * GB, LITTLE_SPACE = 5 * GB
/** Kept recordings have no limit, so say when they use much space or the disk is nearly full. */
function spaceWarning({ audio_files: files = 0, audio_bytes: used = 0, free_bytes: free }: StorageSummary) {
  if (!files) return ''
  if (typeof free === 'number' && free < LITTLE_SPACE) return `Only ${fmtBytes(free)} is free on this Mac, and kept recordings use ${fmtBytes(used)}.`
  return used >= MUCH_AUDIO ? `Kept recordings use ${fmtBytes(used)} on this Mac.` : ''
}

function fmtBytes(n: number) { if (n < 1024 ** 2) return `${Math.round(n / 1024)} KB`; if (n < GB) return `${(n / 1024 ** 2).toFixed(1)} MB`; return `${(n / GB).toFixed(1)} GB` }
function fmtDate(seconds: number) { return new Date(seconds * 1000).toLocaleString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' }) }

export function HistoryPanel({ online, activeId, activeHasAudio, beforeRead, messages, onOpen, onDeleted }: { online: boolean; activeId?: string; activeHasAudio?: boolean; beforeRead: () => Promise<void>; messages: ReactNode; onOpen: (job: Record<string, unknown>) => void; onDeleted: (id: string) => void }) {
  const [items, setItems] = useState<HistoryItem[]>([])
  const [total, setTotal] = useState(0)
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [storage, setStorage] = useState<StorageSummary | null>(null)
  const [storageError, setStorageError] = useState(false)
  const [openingId, setOpeningId] = useState('')
  const [openError, setOpenError] = useState('')
  const [notice, setNotice] = useState('')
  const [target, setTarget] = useState<HistoryItem | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [term, setTerm] = useState(''), [searched, setSearched] = useState('')
  // Only the newest request may change the list, so a slow answer to an earlier search never replaces a later one.
  const newest = useRef(0)

  const flash = (message: string) => { setNotice(message); window.setTimeout(() => setNotice(''), 4000) }

  const loadStorage = async () => {
    try {
      const data = await request<StorageSummary>('/api/storage')
      setStorage(data); setStorageError(false)
    } catch { setStorage(null); setStorageError(true) }
  }

  const loadPage = async (query: string, offset: number) => {
    const turn = ++newest.current
    setLoading(true); setLoadError('')
    try {
      await beforeRead()  // an edit still being saved must show in the results
      const data = await request<HistoryPage>(`/api/jobs?limit=${PAGE_SIZE}&offset=${offset}${query ? `&q=${encodeURIComponent(query)}` : ''}`)
      if (turn !== newest.current) return
      setItems(current => offset ? [...current, ...data.jobs.filter(job => !current.some(item => item.id === job.id))] : data.jobs)
      setTotal(data.total); setLoaded(true); setSearched(query)
    } catch (e) {
      if (turn !== newest.current) return
      setLoadError(readableError(e)); if (!offset) { setItems([]); setTotal(0) }
    } finally { if (turn === newest.current) setLoading(false) }
  }
  const loadFirstPage = async () => { await loadPage(term.trim(), 0); void loadStorage() }
  const loadMore = () => loadPage(searched, items.length)

  useEffect(() => { if (online) void loadFirstPage() }, [online])
  // The audio of the open transcript was deleted beside this list.
  const withAudio = useRef<string>(undefined)
  useEffect(() => {
    if (activeId && !activeHasAudio && withAudio.current === activeId) {
      setItems(current => current.map(item => item.id === activeId ? { ...item, has_audio: false } : item)); void loadStorage()
    }
    withAudio.current = activeHasAudio ? activeId : undefined
  }, [activeId, activeHasAudio])
  // Searches shortly after the last keystroke.
  useEffect(() => {
    if (!online || !loaded || term.trim() === searched) return
    const timer = window.setTimeout(() => void loadPage(term.trim(), 0), 300)
    return () => window.clearTimeout(timer)
  }, [term, online, loaded, searched])

  const openItem = async (item: HistoryItem) => {
    setOpeningId(item.id); setOpenError(''); setNotice('')
    try { await beforeRead(); onOpen(await request<Record<string, unknown>>(`/api/jobs/${encodeURIComponent(item.id)}`)) }
    catch (e) {
      if (statusOf(e) === 404) { setOpenError('This transcript is no longer saved. The list has been refreshed.'); void loadFirstPage() }
      else setOpenError(readableError(e))
    } finally { setOpeningId('') }
  }

  const closeDelete = () => { if (!deleting) { setTarget(null); setDeleteError('') } }

  // The row goes at once: until a slow reload answers, it would still look saved.
  const drop = (id: string) => { setItems(current => current.filter(item => item.id !== id)); setTotal(count => Math.max(0, count - 1)) }

  const confirmDelete = async () => {
    if (!target) return
    const removed = target
    setDeleting(true); setDeleteError('')
    try {
      await request(`/api/jobs/${encodeURIComponent(removed.id)}`, { method: 'DELETE' })
      setTarget(null); drop(removed.id); onDeleted(removed.id); flash('Saved transcript deleted from this Mac.'); void loadFirstPage()
    } catch (e) {
      if (statusOf(e) === 404) { setTarget(null); drop(removed.id); onDeleted(removed.id); flash('That transcript was already deleted.'); void loadFirstPage() }
      else setDeleteError(readableError(e))
    } finally { setDeleting(false) }
  }

  const name = (item: HistoryItem) => item.filename || 'Untitled audio'

  return <section className="panel history-panel" aria-labelledby="history-heading">
    <div className="panel-heading"><div className="step-icon"><History size={13}/></div><div><h2 id="history-heading">Saved transcripts</h2><p>Kept on this Mac until you delete them.</p></div></div>
    {messages}
    {storage && <p className="history-storage" aria-label="Storage summary"><span>{storage.jobs} {storage.jobs === 1 ? 'transcript' : 'transcripts'}</span><i/><span>{storage.batches} {storage.batches === 1 ? 'batch' : 'batches'}</span><i/><span>{fmtBytes(storage.bytes)} used</span>{Boolean(storage.audio_files) && <><i/><span>{storage.audio_files} kept audio, {fmtBytes(storage.audio_bytes ?? 0)}</span></>}</p>}
    {online && (loaded || term) && <div className="search-box history-search"><Search size={15}/><input type="text" aria-label="Search saved transcripts" placeholder="Search names and transcript text…" value={term} maxLength={200} onChange={e => setTerm(e.target.value)} onKeyDown={e => { if (e.key === 'Escape' && term) { e.preventDefault(); setTerm('') } }}/>{term && <button type="button" onClick={() => setTerm('')} aria-label="Clear the search"><X size={14}/></button>}</div>}
    {storage && spaceWarning(storage) && <div className="alert" role="status"><HardDrive size={16}/><div><strong>{spaceWarning(storage)}</strong><span>To free space, open a transcript marked “Audio kept” and delete its audio. The transcript stays.</span></div></div>}
    {storageError && <p className="field-hint">Storage summary unavailable.</p>}
    {notice && <div className="alert success-alert" role="status"><Check size={16}/>{notice}</div>}
    {openError && <div className="alert error-alert" role="alert"><X size={16}/><div><strong>Could not open this transcript</strong><span>{openError}</span></div></div>}
    {!online ? <div className="history-state"><div className="empty-orb warning-orb"><X size={21}/></div><h3>Local engine offline</h3><p>{OFFLINE_MESSAGE}</p></div> : <>
      {loadError && <div className="alert error-alert" role="alert"><X size={16}/><div><strong>Could not load saved transcripts</strong><span>{loadError}</span></div><button className="button-secondary" onClick={() => void (items.length ? loadMore() : loadFirstPage())} disabled={loading}>Try again</button></div>}
      {!loaded && loading && !loadError && <div className="project-loading"><LoaderCircle size={16} className="spin"/> Reading saved transcripts…</div>}
      {loaded && !items.length && !loadError && searched && <div className="history-state" role="status"><h3>No matches for “{searched}”</h3><p>Search looks in file names, speaker names and transcript text. Try a shorter word.</p></div>}
      {loaded && !items.length && !loadError && !searched && <div className="history-state"><div className="empty-orb"><AudioLines size={22}/></div><h3>No saved transcripts yet.</h3><p>Transcribe a file and it will be kept here until you delete it.</p></div>}
      {items.length > 0 && <>
        <ol className="history-list" aria-label="Saved transcripts list">
          {items.map(item => {
            const code = (item.info?.language as string | undefined) || item.language
            return <li key={item.id} className={`history-item${item.id === activeId ? ' is-active' : ''}`}>
              <button className="history-open" onClick={() => void openItem(item)} disabled={Boolean(openingId)} aria-current={item.id === activeId || undefined}>
                <span className="history-name" title={name(item)}>{name(item)}</span>
                <span className="history-meta"><span className={`batch-pill pill-${item.status}`}>{STATUS_LABEL[item.status] ?? item.status}</span><span>{fmtDate(item.created_at)}</span><span>{item.model}</span><span>{code ? languageName(code) : 'Language not recorded'}</span>{item.batch_id && <span className="history-batch">In batch</span>}{item.task === 'translate' && <span className="history-batch">Translated</span>}{Boolean(item.edited_at) && <span className="history-batch">Edited</span>}{item.has_audio && <span className="history-batch">Audio kept</span>}{openingId === item.id && <LoaderCircle size={11} className="spin"/>}</span>
                {item.match && <span className="history-match"><span>{timecode(item.match.start)}</span> <bdi>{item.match.text}</bdi></span>}
              </button>
              <button className="icon-button" onClick={() => { setDeleteError(''); setTarget(item) }} disabled={/^(queued|running)$/.test(item.status)} aria-label={`Delete ${name(item)}`} title={/^(queued|running)$/.test(item.status) ? 'Wait until the transcript finishes before deleting.' : 'Delete transcript'}><Trash2 size={16}/></button>
            </li>
          })}
        </ol>
        <div className="history-foot"><span>Showing {items.length} of {total}</span>{items.length < total && <button className="button-secondary" onClick={() => void loadMore()} disabled={loading}>{loading ? 'Loading…' : 'Load more'}</button>}</div>
      </>}
    </>}
    <Modal open={Boolean(target)} title="Delete saved transcript?" onClose={closeDelete}>
      <p className="dialog-copy">“{target ? name(target) : ''}” with its transcript, edits, AI results{target?.has_audio ? ' and kept audio' : ''} will be removed from this Mac. This cannot be undone.{target?.batch_id ? ' It belongs to a batch: only this file is removed, and the batch keeps its other files.' : ''}</p>
      {deleteError && <div className="dialog-error" role="alert">{deleteError}</div>}
      <div className="dialog-actions"><button className="button-secondary" onClick={closeDelete} disabled={deleting}>Cancel</button><button className="button-danger" onClick={() => void confirmDelete()} disabled={deleting}><Trash2 size={14}/>{deleting ? 'Deleting…' : 'Delete transcript'}</button></div>
    </Modal>
  </section>
}
