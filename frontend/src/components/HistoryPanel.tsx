import { type ReactNode, useEffect, useRef, useState } from 'react'
import { AudioLines, Check, ChevronDown, Folder, FolderInput, History, ListChecks, LoaderCircle, Pencil, Search, Trash2, X, HardDrive } from 'lucide-react'
import { FolderDialog } from '@/components/Folders'
import { ImportTranscript } from '@/components/ImportTranscript'
import { inFolder, listFolders, type FolderCount } from '@/lib/folders'
import { HistoryStorage } from '@/components/HistoryStorage'
import { Modal } from '@/components/Modal'
import { readableError } from '@/lib/errors'
import { api as request, sendJson } from '@/lib/api'
import { languageName } from '@/lib/languages'
import { timecode } from '@/lib/transcript'
import type { Followed } from '@/lib/useFollowJob'

type HistoryItem = { id: string; status: string; created_at: number; model: string; language: string | null; filename: string | null; batch_id: string | null; info: Record<string, unknown> | null; task?: string; edited_at?: number | null; has_audio?: boolean; tags?: string[]; folder?: string | null; match?: { start: number; text: string } | null }
type StorageSummary = { jobs: number; batches: number; bytes: number; audio_files?: number; audio_bytes?: number; free_bytes?: number | null }
type HistoryPage = { jobs: HistoryItem[]; total: number }

const PAGE_SIZE = 50
const COLLECT_SIZE = 200  // the most one list request returns
const REFRESH_MS = 2000
const BULK_LIMIT = 500  // the most one bulk delete request takes
const isBusy = (item: { status: string }) => /^(queued|running)$/.test(item.status)
type TagCount = { tag: string; count: number }
type BulkReply = { deleted: string[]; skipped: Array<{ id: string; reason: string }> }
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

type Props = {
  online: boolean; activeId?: string; activeHasAudio?: boolean; activeTags?: string[]; followed?: Followed; reloadKey: number
  activeFolder?: string | null; onFiled: (id: string, folder: string | null) => void
  beforeRead: () => Promise<void>; messages: ReactNode; onOpen: (job: Record<string, unknown>) => void; onDeleted: (id: string) => void
  onRecordingsDeleted: () => void
}

export function HistoryPanel({ activeFolder, onFiled, online, activeId, activeHasAudio, activeTags, followed, reloadKey, beforeRead, messages, onOpen, onDeleted, onRecordingsDeleted }: Props) {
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

  const [tags, setTags] = useState<TagCount[]>([]), [tag, setTag] = useState(''), [searchedTag, setSearchedTag] = useState('')
  const [selecting, setSelecting] = useState(false), [selected, setSelected] = useState<Set<string>>(new Set()), [bulkOpen, setBulkOpen] = useState(false)
  const noticeTimer = useRef(0)
  const [folders, setFolders] = useState<FolderCount[]>([]), [folder, setFolder] = useState(''), [searchedFolder, setSearchedFolder] = useState('')
  const [moveOpen, setMoveOpen] = useState(false), [renameOpen, setRenameOpen] = useState(false), [importError, setImportError] = useState('')
  // Every transcript matching the search and tag, fetched only when the person asks to select all of them.
  const [allMatching, setAllMatching] = useState<HistoryItem[] | null>(null), [collecting, setCollecting] = useState(false), [collectError, setCollectError] = useState('')
  const collection = useRef(0)
  const listPath = (limit: number, offset: number, query = searched, label = searchedTag, place = searchedFolder) =>
    `/api/jobs?limit=${limit}&offset=${offset}${query ? `&q=${encodeURIComponent(query)}` : ''}${label ? `&tag=${encodeURIComponent(label)}` : ''}${place ? `&folder=${encodeURIComponent(place)}` : ''}`

  const flash = (message: string, duration = 4000) => { window.clearTimeout(noticeTimer.current); setNotice(message); noticeTimer.current = window.setTimeout(() => setNotice(''), duration) }

  const loadStorage = async () => {
    try {
      const data = await request<StorageSummary>('/api/storage')
      setStorage(data); setStorageError(false)
    } catch { setStorage(null); setStorageError(true) }
  }

  const loadTags = async () => {
    try {
      const found = (await request<{ tags: TagCount[] }>('/api/tags')).tags ?? []
      setTags(found)
      // The last transcript with the filtered tag lost it: show everything again.
      if (tag && !found.some(item => item.tag === tag)) { setTag(''); void loadPage(term.trim(), 0, '') }
    } catch { /* the list works without the filter */ }
  }

  const loadFolders = async () => {
    try {
      const found = await listFolders()
      setFolders(found)
      // The folder being shown emptied or was renamed elsewhere: show everything again.
      if (folder && !found.some(item => item.folder === folder)) { setFolder(''); void loadPage(term.trim(), 0, tag, '') }
    } catch { /* the list works without the filter */ }
  }

  const loadPage = async (query: string, offset: number, label = tag, place = folder) => {
    const turn = ++newest.current
    setLoading(true); setLoadError('')
    try {
      await beforeRead()  // an edit still being saved must show in the results
      const data = await request<HistoryPage>(listPath(PAGE_SIZE, offset, query, label, place))
      if (turn !== newest.current) return
      setItems(current => offset ? [...current, ...data.jobs.filter(job => !current.some(item => item.id === job.id))] : data.jobs)
      setTotal(data.total); setLoaded(true); setSearched(query); setSearchedTag(label); setSearchedFolder(place)
    } catch (e) {
      if (turn !== newest.current) return
      setLoadError(readableError(e)); if (!offset) { setItems([]); setTotal(0) }
    } finally { if (turn === newest.current) setLoading(false) }
  }
  const loadFirstPage = async () => { await loadPage(term.trim(), 0); void loadStorage(); void loadTags(); void loadFolders() }
  const loadMore = () => loadPage(searched, items.length, searchedTag, searchedFolder)

  useEffect(() => { if (online) void loadFirstPage() }, [online])
  // The audio of the open transcript was deleted beside this list.
  const withAudio = useRef<string>(undefined)
  useEffect(() => {
    if (activeId && !activeHasAudio && withAudio.current === activeId) {
      setItems(current => current.map(item => item.id === activeId ? { ...item, has_audio: false } : item)); void loadStorage()
    }
    withAudio.current = activeHasAudio ? activeId : undefined
  }, [activeId, activeHasAudio])
  // The open transcript was tagged, or a followed job moved on, beside this list.
  const tagKey = activeTags?.join('\n'), knownTags = useRef({ id: activeId, key: tagKey })
  useEffect(() => {
    const before = knownTags.current
    knownTags.current = { id: activeId, key: tagKey }
    if (!activeId || before.id !== activeId || before.key === tagKey) return
    setItems(current => current.map(item => item.id === activeId ? { ...item, tags: activeTags ?? [] } : item))
    if (tag) void loadPage(term.trim(), 0)
    void loadTags()
  }, [activeId, tagKey])
  // The open transcript was filed beside this list.
  const knownFolder = useRef({ id: activeId, folder: activeFolder })
  useEffect(() => {
    const before = knownFolder.current
    knownFolder.current = { id: activeId, folder: activeFolder }
    if (!activeId || before.id !== activeId || (before.folder ?? null) === (activeFolder ?? null)) return
    setItems(current => current.map(item => item.id === activeId ? { ...item, folder: activeFolder } : item))
    if (folder) void loadPage(term.trim(), 0)
    void loadFolders()
  }, [activeId, activeFolder])
  useEffect(() => {
    if (!followed) return
    setItems(current => current.map(item => item.id === followed.id ? { ...item, status: followed.status } : item))
    if (!isBusy(followed)) void loadStorage()
  }, [followed?.id, followed?.status])
  // A new job was started from here: show it at the top, even if a search or filter was hiding it.
  const seenReload = useRef(reloadKey)
  useEffect(() => {
    if (seenReload.current === reloadKey) return
    seenReload.current = reloadKey
    setTerm(''); setTag(''); setFolder(''); void loadPage('', 0, '', ''); void loadStorage()
  }, [reloadKey])
  // Queued and running jobs move on by themselves. Only the list summaries are read, never the transcripts.
  const busyKey = items.filter(isBusy).map(item => item.id).join()
  useEffect(() => {
    if (!online || !busyKey) return
    let stopped = false, timer: number | undefined
    const refresh = async () => {
      try {
        const data = await request<HistoryPage>(listPath(COLLECT_SIZE, 0))
        if (stopped) return
        const found = new Map(data.jobs.map(job => [job.id, job]))
        setItems(current => current.map(item => isBusy(item) ? found.get(item.id) ?? item : item))
        if (busyKey.split(',').some(id => { const job = found.get(id); return job && !isBusy(job) })) { void loadStorage(); void loadTags(); void loadFolders() }
      } catch { /* tried again shortly */ }
      if (!stopped) timer = window.setTimeout(refresh, REFRESH_MS)
    }
    timer = window.setTimeout(refresh, REFRESH_MS)
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [online, busyKey, searched, searchedTag, searchedFolder])
  // A selection made for one search or tag does not carry to another.
  useEffect(() => { collection.current += 1; setAllMatching(null); setCollecting(false); setCollectError(''); setSelected(new Set()) }, [searched, searchedTag, searchedFolder])
  // Searches shortly after the last keystroke.
  useEffect(() => {
    if (!online || !loaded || term.trim() === searched) return
    const timer = window.setTimeout(() => void loadPage(term.trim(), 0), 300)
    return () => window.clearTimeout(timer)
  }, [term, online, loaded, searched])

  const openItem = async (item: HistoryItem) => {
    setOpeningId(item.id); setOpenError(''); setNotice('')
    try {
      await beforeRead(); onOpen(await request<Record<string, unknown>>(`/api/jobs/${encodeURIComponent(item.id)}`))
      // Where the transcript sits under the list (phones), opening it would otherwise look like nothing happened.
      requestAnimationFrame(() => {
        const panel = document.querySelector('.transcript-panel')
        if (panel && panel.getBoundingClientRect().top > window.innerHeight / 2) panel.scrollIntoView({ block: 'start' })
      })
    }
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

  const chooseTag = (label: string) => { setTag(label); setSelected(new Set()); void loadPage(term.trim(), 0, label) }
  // Rows not on screen can only be selected by asking for every match, and a new search or tag drops that selection.
  const picked = (allMatching ?? items).filter(item => selected.has(item.id) && !isBusy(item))
  const onScreen = new Set(items.map(item => item.id)), unshown = picked.filter(item => !onScreen.has(item.id)).length
  const toggle = (id: string) => setSelected(current => { const next = new Set(current); if (!next.delete(id)) next.add(id); return next })
  const stopSelecting = () => { collection.current += 1; setSelecting(false); setSelected(new Set()); setAllMatching(null); setCollecting(false); setCollectError('') }
  const selectMatching = async () => {
    if (collecting) return
    const turn = ++collection.current
    setCollecting(true); setCollectError('')
    try {
      const found = new Map<string, HistoryItem>()
      for (let offset = 0; ; offset += COLLECT_SIZE) {
        const data = await request<HistoryPage>(listPath(COLLECT_SIZE, offset))
        if (turn !== collection.current) return
        data.jobs.forEach(job => found.set(job.id, job))
        if (!data.jobs.length || offset + data.jobs.length >= data.total) break
      }
      const all = [...found.values()]
      setAllMatching(all); setSelected(new Set(all.filter(item => !isBusy(item)).map(item => item.id)))
    } catch (e) { if (turn === collection.current) setCollectError(readableError(e)) }
    finally { if (turn === collection.current) setCollecting(false) }
  }
  // Select and Done each remove the button that was pressed, so the keyboard focus moves to what replaced it.
  const selectToggle = useRef<HTMLButtonElement>(null), selectAll = useRef<HTMLButtonElement>(null), wasSelecting = useRef(false)
  useEffect(() => {
    if (selecting) selectAll.current?.focus()
    else if (wasSelecting.current) selectToggle.current?.focus()
    wasSelecting.current = selecting
  }, [selecting])
  const closeBulk = () => { if (!deleting) { setBulkOpen(false); setDeleteError('') } }
  const confirmBulk = async () => {
    const ids = picked.map(item => item.id)
    setDeleting(true); setDeleteError('')
    let removed = 0, running = 0, gone = 0
    const forget = (id: string) => { drop(id); onDeleted(id) }
    try {
      for (let at = 0; at < ids.length; at += BULK_LIMIT) {
        const reply = await request<BulkReply>('/api/jobs/delete', sendJson('POST', { ids: ids.slice(at, at + BULK_LIMIT) }))
        reply.deleted.forEach(forget); removed += reply.deleted.length
        for (const skip of reply.skipped) {
          if (skip.reason === 'still running') running += 1
          else { gone += 1; forget(skip.id) }  // already deleted elsewhere, as after a single delete
        }
      }
      setBulkOpen(false); stopSelecting()
      const skipped = [running && `${running} still running`, gone && `${gone} already deleted`].filter(Boolean).join(', ')
      flash(`Deleted ${removed} ${removed === 1 ? 'transcript' : 'transcripts'} from this Mac.${skipped ? ` Skipped ${running + gone}: ${skipped}.` : ''}`, skipped ? 10_000 : 4000)
    } catch (e) { setDeleteError(readableError(e)) } finally { setDeleting(false); void loadFirstPage() }
  }

  const chooseFolder = (place: string) => { setFolder(place); setSelected(new Set()); void loadPage(term.trim(), 0, tag, place) }
  const moveSelected = async (target: string) => {
    const ids = picked.map(item => item.id)
    let moved = 0, saved: string | null = null
    for (let at = 0; at < ids.length; at += BULK_LIMIT) {
      const reply = await request<{ folder: string | null; moved: string[] }>('/api/jobs/folder', sendJson('POST', { ids: ids.slice(at, at + BULK_LIMIT), folder: target || null }))
      saved = reply.folder; moved += reply.moved.length
      reply.moved.forEach(id => onFiled(id, reply.folder))
    }
    setMoveOpen(false); stopSelecting()
    flash(`${saved ? `Moved to ${saved}` : 'Removed from folders'}: ${moved} ${moved === 1 ? 'transcript' : 'transcripts'}.`)
    void loadFirstPage()
  }
  const renameFolder = async (to: string) => {
    const reply = await request<{ folder: string }>('/api/folders/rename', sendJson('POST', { folder, to }))
    if (activeId && inFolder(activeFolder, folder)) onFiled(activeId, reply.folder + activeFolder!.slice(folder.length))
    setRenameOpen(false); setFolder(reply.folder); setFolders(await listFolders().catch(() => [])); void loadPage(term.trim(), 0, tag, reply.folder)
  }
  const imported = (jobs: Array<Record<string, unknown>>) => {
    if (!jobs.length) return
    setTerm(''); setTag('')
    void loadPage('', 0, ''); void loadStorage(); void loadTags(); void loadFolders()
    flash(`Imported ${jobs.length} ${jobs.length === 1 ? 'transcript' : 'transcripts'}.`)
    if (jobs.length === 1) void beforeRead().then(() => onOpen(jobs[0])).catch(e => setImportError(readableError(e)))
  }

  const name = (item: HistoryItem) => item.filename || 'Untitled audio'

  return <section className="panel history-panel" aria-labelledby="history-heading">
    <div className="panel-heading"><div className="step-icon"><History size={13}/></div><div><h2 id="history-heading">Saved transcripts</h2><p>Kept on this Mac until you delete them.</p></div></div>
    {messages}
    {storage && <p className="history-storage" aria-label="Storage summary"><span>{storage.jobs} {storage.jobs === 1 ? 'transcript' : 'transcripts'}</span><i/><span>{storage.batches} {storage.batches === 1 ? 'batch' : 'batches'}</span><i/><span>{fmtBytes(storage.bytes)} used</span>{Boolean(storage.audio_files) && <><i/><span>{storage.audio_files} kept audio, {fmtBytes(storage.audio_bytes ?? 0)}</span></>}</p>}
    <HistoryStorage online={online} onRecordingsDeleted={() => { onRecordingsDeleted(); void loadFirstPage() }} onRestored={() => void loadFirstPage()}/>
    {online && (loaded || term) && <div className="search-box history-search"><Search size={15}/><input type="text" aria-label="Search saved transcripts" placeholder="Search names and transcript text…" value={term} maxLength={200} onChange={e => setTerm(e.target.value)} onKeyDown={e => { if (e.key === 'Escape' && term) { e.preventDefault(); setTerm('') } }}/>{term && <button type="button" onClick={() => setTerm('')} aria-label="Clear the search"><X size={14}/></button>}</div>}
    {online && loaded && <div className="history-toolbar">
      {(folders.length > 0 || folder) && <span className="select-wrap tag-filter"><select aria-label="Filter by folder" value={folder} onChange={e => chooseFolder(e.target.value)}>
        <option value="">All folders</option>
        {folders.map(item => <option key={item.folder} value={item.folder}>{item.folder} ({item.count})</option>)}
      </select><ChevronDown size={15}/></span>}
      {folder && <button type="button" className="button-secondary icon-only" onClick={() => setRenameOpen(true)} aria-label="Rename folder" title="Rename folder"><Pencil size={14}/></button>}
      {!selecting && <ImportTranscript folder={folder} onImported={imported} onError={setImportError}/>}
      {(tags.length > 0 || tag) && <span className="select-wrap tag-filter"><select aria-label="Filter by tag" value={tag} onChange={e => chooseTag(e.target.value)}>
        <option value="">All tags</option>
        {tags.map(item => <option key={item.tag} value={item.tag}>{item.tag} ({item.count})</option>)}
      </select><ChevronDown size={15}/></span>}
      {!selecting && items.length > 0 && <button type="button" ref={selectToggle} className="button-secondary select-toggle" onClick={() => setSelecting(true)}><ListChecks size={14}/> Select</button>}
      {selecting && <div className="bulk-bar" role="group" aria-label="Selected transcripts">
        <span role="status">{collecting ? 'Selecting…' : `${picked.length} selected${unshown ? `, ${unshown} of them not shown` : ''}`}</span>
        <button type="button" ref={selectAll} className="button-secondary" onClick={() => { collection.current += 1; setCollecting(false); setAllMatching(null); setSelected(new Set(items.filter(item => !isBusy(item)).map(item => item.id))) }}>Select all shown</button>
        {total > items.length && <button type="button" className="button-secondary" aria-disabled={collecting} onClick={() => void selectMatching()}>Select all {total} {searched || searchedTag || searchedFolder ? 'matching' : 'saved'}</button>}
        <button type="button" className="button-secondary" disabled={!picked.length || collecting} onClick={() => setMoveOpen(true)}><FolderInput size={14}/> Move to folder</button>
        <button type="button" className="button-danger" disabled={!picked.length || collecting} onClick={() => { setDeleteError(''); setBulkOpen(true) }}><Trash2 size={14}/> Delete selected</button>
        <button type="button" className="button-secondary" onClick={stopSelecting}>Done</button>
      </div>}
      {selecting && collectError && <div className="dialog-error bulk-error" role="alert">Could not select every transcript: {collectError}</div>}
    </div>}
    {storage && spaceWarning(storage) && <div className="alert" role="status"><HardDrive size={16}/><div><strong>{spaceWarning(storage)}</strong><span>To free space, open a transcript marked “Audio kept” and delete its audio. The transcript stays.</span></div></div>}
    {storageError && <p className="field-hint">Storage summary unavailable.</p>}
    {notice && <div className="alert success-alert" role="status"><Check size={16}/>{notice}</div>}
    {importError && <div className="alert error-alert" role="alert"><X size={16}/><div><strong>Could not import</strong><span>{importError}</span></div></div>}
    {openError && <div className="alert error-alert" role="alert"><X size={16}/><div><strong>Could not open this transcript</strong><span>{openError}</span></div></div>}
    {!online ? <div className="history-state"><div className="empty-orb warning-orb"><X size={21}/></div><h3>Local engine offline</h3><p>{OFFLINE_MESSAGE}</p></div> : <>
      {loadError && <div className="alert error-alert" role="alert"><X size={16}/><div><strong>Could not load saved transcripts</strong><span>{loadError}</span></div><button className="button-secondary" onClick={() => void (items.length ? loadMore() : loadFirstPage())} disabled={loading}>Try again</button></div>}
      {!loaded && loading && !loadError && <div className="project-loading"><LoaderCircle size={16} className="spin"/> Reading saved transcripts…</div>}
      {loaded && !items.length && !loadError && !searched && !searchedTag && searchedFolder && <div className="history-state" role="status"><h3>No transcripts in “{searchedFolder}”</h3><p>Choose “All folders” to see everything.</p></div>}
      {loaded && !items.length && !loadError && !searched && searchedTag && <div className="history-state" role="status"><h3>No transcripts tagged “{searchedTag}”</h3><p>Choose “All tags” to see everything.</p></div>}
      {loaded && !items.length && !loadError && searched && <div className="history-state" role="status"><h3>No matches for “{searched}”</h3><p>Search looks in file names, speaker names and transcript text. Try a shorter word.</p></div>}
      {loaded && !items.length && !loadError && !searched && !searchedTag && !searchedFolder && <div className="history-state"><div className="empty-orb"><AudioLines size={22}/></div><h3>No saved transcripts yet.</h3><p>Transcribe a file and it will be kept here until you delete it.</p></div>}
      {items.length > 0 && <>
        <ol className="history-list" aria-label="Saved transcripts list">
          {items.map(item => {
            const code = (item.info?.language as string | undefined) || item.language
            return <li key={item.id} className={`history-item${item.id === activeId ? ' is-active' : ''}`}>
              {selecting && <label className="history-check"><input type="checkbox" checked={selected.has(item.id) && !isBusy(item)} disabled={isBusy(item)} onChange={() => toggle(item.id)} aria-label={`Select ${name(item)}`}/></label>}
              <button className="history-open" onClick={() => void openItem(item)} disabled={Boolean(openingId)} aria-current={item.id === activeId || undefined}>
                <span className="history-name" title={name(item)}>{name(item)}</span>
                <span className="history-meta"><span className={`batch-pill pill-${item.status}`}>{STATUS_LABEL[item.status] ?? item.status}</span><span>{fmtDate(item.created_at)}</span>{item.info?.imported ? <span className="history-batch">Imported</span> : <><span>{item.model}</span><span>{code ? languageName(code) : 'Language not recorded'}</span></>}{item.folder && <span className="history-folder"><Folder size={11} aria-hidden="true"/><bdi>{item.folder}</bdi></span>}{item.batch_id && <span className="history-batch">In batch</span>}{item.task === 'translate' && <span className="history-batch">Translated</span>}{Boolean(item.edited_at) && <span className="history-batch">{item.info?.vocabulary_edited_at === item.edited_at ? 'Fixes applied' : 'Edited'}</span>}{item.has_audio && <span className="history-batch">Audio kept</span>}{openingId === item.id && <LoaderCircle size={11} className="spin"/>}</span>
                {Boolean(item.tags?.length) && <span className="history-tags">{item.tags!.map(label => <span key={label} className="tag-chip"><bdi>{label}</bdi></span>)}</span>}
                {item.match && <span className="history-match">{item.info?.timed !== false && <span>{timecode(item.match.start)}</span>} <bdi>{item.match.text}</bdi></span>}
              </button>
              {!selecting && <button className="icon-button" onClick={() => { setDeleteError(''); setTarget(item) }} disabled={/^(queued|running)$/.test(item.status)} aria-label={`Delete ${name(item)}`} title={/^(queued|running)$/.test(item.status) ? 'Wait until the transcript finishes before deleting.' : 'Delete transcript'}><Trash2 size={16}/></button>}
            </li>
          })}
        </ol>
        <div className="history-foot"><span>Showing {items.length} of {total}</span>{items.length < total && <button className="button-secondary" onClick={() => void loadMore()} disabled={loading}>{loading ? 'Loading…' : 'Load more'}</button>}</div>
      </>}
    </>}
    <FolderDialog open={moveOpen} title="Move the selected transcripts" label="Folder (leave empty to remove them from their folder)" initial={folder}
      action={value => value ? `Move ${picked.length}` : `Remove ${picked.length} from folders`} folders={folders} onClose={() => setMoveOpen(false)} onSubmit={moveSelected}/>
    <FolderDialog open={renameOpen} title={`Rename “${folder}”`} label="New name" initial={folder} required action={() => 'Rename'} folders={[]}
      onClose={() => setRenameOpen(false)} onSubmit={renameFolder}/>
    <Modal open={bulkOpen} title="Delete the selected transcripts?" onClose={closeBulk}>
      <p className="dialog-copy">{picked.length} saved {picked.length === 1 ? 'transcript' : 'transcripts'}, with their edits, AI results{picked.some(item => item.has_audio) ? ' and kept audio' : ''}, will be removed from this Mac.{unshown ? ` ${unshown} of them are not shown in the list.` : ''} This cannot be undone.</p>
      {deleteError && <div className="dialog-error" role="alert">{deleteError}</div>}
      <div className="dialog-actions"><button className="button-secondary" onClick={closeBulk} disabled={deleting}>Cancel</button><button className="button-danger" onClick={() => void confirmBulk()} disabled={deleting || !picked.length}><Trash2 size={14}/>{deleting ? 'Deleting…' : `Delete ${picked.length}`}</button></div>
    </Modal>
    <Modal open={Boolean(target)} title="Delete saved transcript?" onClose={closeDelete}>
      <p className="dialog-copy">“{target ? name(target) : ''}” with its transcript, edits, AI results{target?.has_audio ? ' and kept audio' : ''} will be removed from this Mac. This cannot be undone.{target?.batch_id ? ' It belongs to a batch: only this file is removed, and the batch keeps its other files.' : ''}</p>
      {deleteError && <div className="dialog-error" role="alert">{deleteError}</div>}
      <div className="dialog-actions"><button className="button-secondary" onClick={closeDelete} disabled={deleting}>Cancel</button><button className="button-danger" onClick={() => void confirmDelete()} disabled={deleting}><Trash2 size={14}/>{deleting ? 'Deleting…' : 'Delete transcript'}</button></div>
    </Modal>
  </section>
}
