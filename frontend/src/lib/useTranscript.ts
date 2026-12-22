import { useCallback, useEffect, useRef, useState } from 'react'
import { api, sendJson } from './api'
import { dropDraft, saveDraft, type Draft } from './session'
import { sameTranscript, toStored, type Segment } from './transcript'

const SAVE_DELAY_MS = 800
const DRAFT_DELAY_MS = 500
const RETRY_MS = 15_000
const TYPING_PAUSE_MS = 1200  // edits to one line closer together than this undo as one step
const UNDO_LIMIT = 100

export type SaveState = 'clean' | 'pending' | 'saving' | 'saved' | 'failed' | 'conflict' | 'gone'
// The copy the engine holds. `editedAt` is sent back on save, so a newer edit from another window is not overwritten.
type Stored = { jobId: string; rows: Segment[]; editedAt: number | null | undefined }
type Load = { jobId?: string; editedAt?: number | null; unsaved?: Segment[] }
type History = { past: Segment[][]; rows: Segment[]; future: Segment[][] }

/** One editable transcript: its lines, undo and redo, and saving to the engine shortly after each change.
 *  Until a save succeeds the edits are also kept in this browser. `onLost` reports edits that could not be saved after
 *  another transcript was opened, so they can be offered for recovery. */
export function useTranscript(onSaved: (jobId: string, rows: Segment[], editedAt: number) => void, onLost: (draft: Draft) => void) {
  const [history, setHistory] = useState<History>({ past: [], rows: [], future: [] })
  const [saveState, setSaveState] = useState<SaveState>('clean')
  const [editedAt, setEditedAt] = useState<number | null>(null)
  const stored = useRef<Stored | null>(null)
  const latest = useRef(history.rows)
  const queue = useRef<Promise<void>>(Promise.resolve())
  const typing = useRef({ key: '', at: 0 })
  const callbacks = useRef({ onSaved, onLost })
  useEffect(() => { callbacks.current = { onSaved, onLost } })
  const [saves, setSaves] = useState(0)
  const drafted = useRef('')  // the job whose draft this editor wrote
  latest.current = history.rows
  const saveBlocked = useRef(saveState)
  saveBlocked.current = saveState

  const keepDraft = useCallback((target: Stored, rows: Segment[]): Draft => {
    const draft = { jobId: target.jobId, baseline: target.rows, segments: rows, savedAt: Date.now(), editedAt: target.editedAt }
    drafted.current = target.jobId; saveDraft(draft)
    return draft
  }, [])

  // Saves run one after another, so each one knows the edit time the previous one was given.
  const push = useCallback((target: Stored, rows: Segment[], keepalive = false) => {
    queue.current = queue.current.then(async () => {
      if (sameTranscript(target.rows, rows)) { target.rows = rows; if (stored.current === target && latest.current === rows) setSaveState(state => state === 'clean' ? state : 'saved'); return }
      if (stored.current === target) setSaveState('saving')
      try {
        const body = { segments: toStored(rows), ...(target.editedAt === undefined ? {} : { base_edited_at: target.editedAt }) }
        const reply = await api<{ edited_at: number }>(`/api/jobs/${encodeURIComponent(target.jobId)}/segments`, { ...sendJson('PUT', body), keepalive })
        target.rows = rows; target.editedAt = reply.edited_at
        // Counting the save re-checks the lines on screen: an undo made while it ran has to be sent as well.
        if (stored.current === target) { setEditedAt(reply.edited_at); setSaveState(latest.current === rows ? 'saved' : 'pending'); setSaves(count => count + 1) }
        if (stored.current !== target || latest.current === rows) dropDraft(target.jobId)
        callbacks.current.onSaved(target.jobId, rows, reply.edited_at)
      } catch (error) {
        const draft = keepDraft(target, stored.current === target ? latest.current : rows)
        if (stored.current !== target) callbacks.current.onLost(draft)
        else setSaveState(({ 404: 'gone', 409: 'conflict' } as Record<number, SaveState>)[(error as { status?: number }).status ?? 0] ?? 'failed')
      }
    })
    return queue.current
  }, [keepDraft])

  const flush = useCallback(() => stored.current && saveBlocked.current !== 'conflict' ? push(stored.current, latest.current) : queue.current, [push])
  // A page that closes suddenly keeps these. Undoing back to the saved text removes them again.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const target = stored.current
      if (!target) return
      if (!sameTranscript(target.rows, history.rows)) keepDraft(target, history.rows)
      else if (drafted.current === target.jobId) { drafted.current = ''; dropDraft(target.jobId) }
    }, DRAFT_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [history.rows, saves, keepDraft])
  useEffect(() => {
    const target = stored.current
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
      if (!target || sameTranscript(target.rows, latest.current)) return
      keepDraft(target, latest.current)
      if (saveBlocked.current !== 'conflict') void push(target, latest.current, true)
    }
    window.addEventListener('pagehide', leave)
    return () => window.removeEventListener('pagehide', leave)
  }, [push, keepDraft])

  /** Shows another transcript. Pending edits to the previous one are saved first. `unsaved` starts with recovered edits. */
  const load = useCallback((rows: Segment[], { jobId, editedAt: at, unsaved }: Load = {}) => {
    const leaving = stored.current
    // A conflict was never settled, so those edits are kept for recovery instead of being saved over the other version.
    if (leaving && saveBlocked.current === 'conflict' && leaving.jobId !== jobId) callbacks.current.onLost(keepDraft(leaving, latest.current))
    else if (leaving && leaving.jobId === jobId && saveBlocked.current === 'conflict') dropDraft(leaving.jobId)
    else void flush()
    stored.current = jobId ? { jobId, rows, editedAt: at } : null
    typing.current = { key: '', at: 0 }
    saveBlocked.current = 'clean'
    setSaveState('clean'); setEditedAt(at ?? null)
    setHistory({ past: unsaved ? [rows] : [], rows: unsaved ?? rows, future: [] })
  }, [flush, keepDraft])

  /** Closes a transcript that was deleted. Its unsaved edits go with it. */
  const discard = useCallback(() => { stored.current = null; load([]) }, [load])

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

  return { rows: history.rows, stored, saveState, editedAt, canUndo: history.past.length > 0, canRedo: history.future.length > 0, load, discard, edit, undo, redo, flush, overwrite }
}

export type Transcript = ReturnType<typeof useTranscript>
