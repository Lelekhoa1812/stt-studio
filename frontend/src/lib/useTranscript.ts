import { useCallback, useEffect, useRef, useState } from 'react'
import { api, sendJson } from './api'
import { dropDraft, dropSavedText, editorId, newDraftId, projectKey, saveDraft, type Draft } from './session'
import { sameTranscript, toStored, type Segment } from './transcript'

const SAVE_DELAY_MS = 800
const DRAFT_DELAY_MS = 500
const RETRY_MS = 15_000
const TYPING_PAUSE_MS = 1200  // edits to one line closer together than this undo as one step
const UNDO_LIMIT = 100

type Names = Record<string, string>
const flat = (names: Names) => JSON.stringify(Object.entries(names).filter(([, name]) => name.trim()).sort())

export type SaveState = 'clean' | 'pending' | 'saving' | 'saved' | 'failed' | 'conflict' | 'gone'
// The copy the engine holds. `editedAt` is sent back on save, so a newer edit from another window is not overwritten.
// A saved project (`local`) is never sent to the engine: its edits are only kept as a draft until the person saves it.
// `last`: the edits as they were when another transcript was opened. `settled`: those were handed over for recovery, or the
// person chose another version, so saves still waiting must neither store nor report them again.
type Stored = { draftId: string; last?: Segment[]; settled?: boolean; local?: boolean; names?: string; jobId: string; rows: Segment[]; editedAt: number | null | undefined }
// `settled`: this version replaces the edits on screen, which can go.
// `from`: a recovered draft whose edits are shown on top of `rows`.
type Load = { from?: Draft; projectId?: string; names?: Names; settled?: boolean; jobId?: string; editedAt?: number | null; unsaved?: Segment[] }
type History = { past: Segment[][]; rows: Segment[]; future: Segment[][] }

/** One editable transcript: its lines, undo and redo, and saving to the engine shortly after each change.
 *  Until a save succeeds the edits are also kept in this browser. `onLost` reports edits that could not be saved after
 *  another transcript was opened, so they can be offered for recovery. */
export function useTranscript(kind: 'workspace' | 'history', onSaved: (jobId: string, rows: Segment[], editedAt: number) => void, onLost: (draft: Draft) => void, names: Names = {}) {
  const [history, setHistory] = useState<History>({ past: [], rows: [], future: [] })
  const [saveState, setSaveState] = useState<SaveState>('clean')
  const [editedAt, setEditedAt] = useState<number | null>(null)
  const [version, setVersion] = useState(0)  // counts loads: line ids repeat from one loaded text to the next
  const stored = useRef<Stored | null>(null)
  const latest = useRef(history.rows)
  const queue = useRef<Promise<void>>(Promise.resolve())
  const typing = useRef({ key: '', at: 0 })
  const callbacks = useRef({ onSaved, onLost })
  useEffect(() => { callbacks.current = { onSaved, onLost } })
  const [saves, setSaves] = useState(0)
  const owner = editorId(kind)
  const dropOwnDraft = useCallback((target: Stored) => dropDraft({ id: target.draftId }), [])
  latest.current = history.rows
  const latestNames = useRef(names)
  latestNames.current = names
  const nameKey = flat(names)
  const saveBlocked = useRef(saveState)
  saveBlocked.current = saveState

  const keepDraft = useCallback((target: Stored, rows: Segment[]): Draft => {
    const draft = { id: target.draftId, owner, jobId: target.jobId, baseline: target.rows, segments: rows, savedAt: Date.now(), editedAt: target.editedAt, ...(target.local ? { names: latestNames.current } : {}) }
    saveDraft(draft)
    return draft
  }, [owner])

  const unchanged = (target: Stored, rows: Segment[]) => sameTranscript(target.rows, rows) && (!target.local || target.names === flat(latestNames.current))

  // Saves run one after another, so each one knows the edit time the previous one was given.
  const push = useCallback((target: Stored, rows: Segment[], keepalive = false) => {
    if (target.local) return queue.current
    queue.current = queue.current.then(async () => {
      if (target.settled) return
      if (sameTranscript(target.rows, rows)) { target.rows = rows; if (stored.current === target && latest.current === rows) setSaveState(state => state === 'clean' ? state : 'saved'); return }
      if (stored.current === target) setSaveState('saving')
      try {
        const body = { segments: toStored(rows), ...(target.editedAt === undefined ? {} : { base_edited_at: target.editedAt }) }
        const reply = await api<{ edited_at: number }>(`/api/jobs/${encodeURIComponent(target.jobId)}/segments`, { ...sendJson('PUT', body), keepalive })
        target.rows = rows; target.editedAt = reply.edited_at
        // Counting the save re-checks the lines on screen: an undo made while it ran has to be sent as well.
        if (stored.current === target) { setEditedAt(reply.edited_at); setSaveState(latest.current === rows ? 'saved' : 'pending'); setSaves(count => count + 1) }
        if (rows === (stored.current === target ? latest.current : target.last)) {
          dropOwnDraft(target)
          dropSavedText(target.jobId, rows)
        }
        callbacks.current.onSaved(target.jobId, rows, reply.edited_at)
      } catch (error) {
        if (target.settled || stored.current !== target && rows !== target.last) return  // the last edits are next in the queue
        const status = (error as { status?: number }).status ?? 0
        if (status === 404 && kind === 'workspace' && stored.current === target) {
          // Deleted elsewhere: only this window has the text now, so it is kept like unsaved project edits.
          dropOwnDraft(target)
          stored.current = { draftId: newDraftId(), local: true, jobId: projectKey(`deleted-${target.jobId}`), rows: target.rows, names: flat(latestNames.current), editedAt: null }
          keepDraft(stored.current, latest.current); setSaveState('gone'); setSaves(count => count + 1)
          return
        }
        const draft = keepDraft(target, stored.current === target ? latest.current : rows)
        if (stored.current !== target) { target.settled = true; callbacks.current.onLost(draft) }
        else setSaveState(({ 404: 'gone', 409: 'conflict' } as Record<number, SaveState>)[status] ?? 'failed')
      }
    })
    return queue.current
  }, [kind, keepDraft, dropOwnDraft])

  const flush = useCallback(() => stored.current && saveBlocked.current !== 'conflict' ? push(stored.current, latest.current) : queue.current, [push])
  // A page that closes suddenly keeps these. Undoing back to the saved text removes them again.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const target = stored.current
      if (!target) return
      if (!unchanged(target, history.rows)) keepDraft(target, history.rows)
      else dropOwnDraft(target)
    }, DRAFT_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [history.rows, nameKey, saves, keepDraft, dropOwnDraft])
  useEffect(() => {
    const target = stored.current
    if (target?.local) return
    if (!target || sameTranscript(target.rows, history.rows)) { if (target) setSaveState(state => state === 'clean' ? state : 'saved'); return }
    if (saveBlocked.current === 'conflict') return  // the person decides which version wins first
    setSaveState('pending')
    const timer = window.setTimeout(() => void push(target, history.rows), SAVE_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [history.rows, saves, push])

  // A save that failed (for example, the engine was restarting) is tried again without waiting for another edit.
  useEffect(() => {
    if (saveState !== 'failed') return
    const timer = window.setTimeout(() => { if (stored.current) void push(stored.current, latest.current) }, RETRY_MS)
    return () => window.clearTimeout(timer)
  }, [saveState, push])

  // Closing the tab inside the save delay must not lose the last words typed. The browser refuses this last request for a
  // long transcript, so the draft is written first and offered on the next visit.
  useEffect(() => {
    const leave = () => {
      const target = stored.current
      if (!target || unchanged(target, latest.current)) return
      keepDraft(target, latest.current)
      if (saveBlocked.current !== 'conflict') void push(target, latest.current, true)
    }
    window.addEventListener('pagehide', leave)
    return () => window.removeEventListener('pagehide', leave)
  }, [push, keepDraft])

  /** Shows another transcript. Pending edits to the previous one are saved first. `unsaved` starts with recovered edits. */
  const load = useCallback((rows: Segment[], { jobId, editedAt: at, from, unsaved = from?.segments, projectId, names: savedNames, settled }: Load = {}) => {
    const leaving = stored.current
    if (leaving) leaving.last = latest.current
    // A conflict was never settled, so those edits are kept for recovery instead of being saved over the other version.
    // The person was asked before a project's edits are replaced.
    if (leaving && (leaving.local || settled)) { leaving.settled = true; dropOwnDraft(leaving) }
    else if (leaving && saveBlocked.current === 'conflict') { leaving.settled = true; callbacks.current.onLost(keepDraft(leaving, latest.current)) }
    else void flush()
    const draftId = from?.id ?? newDraftId()
    stored.current = jobId ? { draftId, jobId, rows, editedAt: at } : projectId ? { draftId, local: true, jobId: projectKey(projectId), rows, names: flat(savedNames ?? {}), editedAt: at ?? null } : null
    if (from) saveDraft({ ...from, owner })  // other windows stop offering it
    typing.current = { key: '', at: 0 }
    saveBlocked.current = 'clean'
    setSaveState('clean'); setEditedAt(at ?? null); setVersion(count => count + 1)
    setHistory({ past: unsaved ? [rows] : [], // Line ids restart on each visit, so recovered lines get fresh ones that no later split can repeat.
      rows: unsaved?.map((row, i) => ({ ...row, id: `kept-${i}` })) ?? rows, future: [] })
  }, [flush, keepDraft, dropOwnDraft, owner])

  /** Closes a transcript that was deleted. Its unsaved edits go with it. */
  const discard = useCallback(() => { stored.current = null; load([]) }, [load])

  /** Keeps a transcript on screen after its saved copy was deleted. Later edits are held as a draft, measured against the
   *  saved project when there is one, so only edits that project lacks are written to this browser. */
  const detach = useCallback((project?: { id: string; rows: Segment[]; names?: Names; savedAt?: number }) => {
    const id = stored.current?.jobId
    if (stored.current) dropOwnDraft(stored.current)
    stored.current = { draftId: newDraftId(), local: true, jobId: projectKey(project?.id ?? `deleted-${id}`), rows: project?.rows ?? latest.current, names: flat(project?.names ?? latestNames.current), editedAt: project?.savedAt ?? null }
    setSaves(count => count + 1); saveBlocked.current = 'gone'; setSaveState('gone')
  }, [dropOwnDraft])

  /** The screen was just saved as a project. Edits from here on are measured against that copy. */
  const savedAsProject = useCallback((projectId: string, savedAt: number) => {
    if (stored.current && !stored.current.local) return  // the engine keeps this transcript
    if (stored.current) dropOwnDraft(stored.current)
    stored.current = { draftId: newDraftId(), local: true, jobId: projectKey(projectId), rows: latest.current, names: flat(latestNames.current), editedAt: savedAt }
  }, [dropOwnDraft])

  /** The other editor saved text that this one continues from, so the next save here belongs on top of it. */
  const continueFrom = useCallback((jobId: string, rows: Segment[], at: number) => {
    const target = stored.current
    if (!target || target.local || target.jobId !== jobId) return
    target.rows = rows; target.editedAt = at
    setEditedAt(at); setSaves(count => count + 1)
  }, [])

  /** Edits on screen that are not saved yet, or null. */
  const pendingEdits = useCallback(() => {
    const target = stored.current
    return target && !unchanged(target, latest.current) ? { jobId: target.jobId, baseline: target.rows, editedAt: target.editedAt, segments: latest.current, local: Boolean(target.local) } : null
  }, [])

  const edit = useCallback((change: (rows: Segment[]) => Segment[], typingKey = '') => {
    const now = Date.now()
    const continues = Boolean(typingKey) && typing.current.key === typingKey && now - typing.current.at < TYPING_PAUSE_MS
    typing.current = { key: typingKey, at: now }
    setHistory(current => {
      const rows = change(current.rows)
      if (rows === current.rows) return current
      return { past: continues && current.past.length ? current.past : [...current.past.slice(1 - UNDO_LIMIT), current.rows], rows, future: [] }
    })
  }, [])

  const undo = useCallback(() => { typing.current.key = ''; setHistory(({ past, rows, future }) => past.length ? { past: past.slice(0, -1), rows: past[past.length - 1], future: [rows, ...future] } : { past, rows, future }) }, [])
  const redo = useCallback(() => { typing.current.key = ''; setHistory(({ past, rows, future }) => future.length ? { past: [...past, rows], rows: future[0], future: future.slice(1) } : { past, rows, future }) }, [])

  /** After a conflict: save this version over the newer one. */
  const overwrite = useCallback(() => { if (!stored.current) return; stored.current.editedAt = undefined; void push(stored.current, latest.current) }, [push])

  return { rows: history.rows, version, latest, stored, saveState, editedAt, canUndo: history.past.length > 0, canRedo: history.future.length > 0, load, discard, detach, continueFrom, savedAsProject, pendingEdits, edit, undo, redo, flush, overwrite }
}

export type Transcript = ReturnType<typeof useTranscript>
