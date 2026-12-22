// What this browser remembers between visits: the default language, the chosen model, a running job, and edits not yet saved to the engine.
import { isLanguageCode } from './languages'
import { REPOSITORY_ID } from './models'
import { sameTranscript, type Segment } from './transcript'

const LANGUAGE_KEY = 'sttStudio.defaultLanguage', MODEL_KEY = 'sttStudio.model', DRAFT_KEY = 'sttStudio.draft', RUNNING_KEY = 'sttStudio.runningJob', NAMES_KEY = 'sttStudio.speakerNames'

function read(key: string): any { try { return JSON.parse(window.localStorage.getItem(key) || 'null') } catch { return null } }
function write(key: string, value: unknown) { try { if (value === null) window.localStorage.removeItem(key); else window.localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage is full or blocked */ } }

export function savedDefaultLanguage(): string {
  try { const saved = window.localStorage.getItem(LANGUAGE_KEY); if (saved && isLanguageCode(saved)) return saved } catch { /* blocked */ }
  return 'auto'
}
/** The model chosen last. `custom` tells one typed in by hand, which the engine does not list, from one it no longer offers. */
export type SavedModel = { id: string; custom: boolean }
export function savedModel(): SavedModel | null {
  const saved = read(MODEL_KEY)
  return typeof saved?.id === 'string' && saved.id && (!saved.custom || REPOSITORY_ID.test(saved.id)) ? { id: saved.id, custom: Boolean(saved.custom) } : null
}
export const saveModel = (id: string, custom: boolean) => write(MODEL_KEY, { id, custom })
export function saveDefaultLanguage(code: string) { try { window.localStorage.setItem(LANGUAGE_KEY, code) } catch { /* blocked */ } }

// The transcript as the engine or the saved project last had it (baseline) and the edits on top of it. A project's draft uses
// projectKey() as its jobId and also carries speaker names, because a project keeps those itself. `editedAt` is the save the
// edits were made on: the engine's edit time, or the project's savedAt. `owner` is the editor that
// wrote it, and `id` tells apart two drafts of the same transcript.
export type Draft = { id: string; owner?: string; names?: Record<string, string>; jobId: string; baseline: Segment[]; segments: Segment[]; savedAt: number; editedAt?: number | null }
// Older versions stored a single draft, without an owner or an id.
export function readDrafts(): Draft[] {
  const saved = read(DRAFT_KEY)
  return (Array.isArray(saved) ? saved : [saved]).filter(draft => draft && typeof draft.jobId === 'string' && draft.jobId && Array.isArray(draft.segments) && Array.isArray(draft.baseline) && (draft.names || !sameTranscript(draft.segments, draft.baseline))).map((draft: Draft) => ({ ...draft, id: draft.id ?? `${draft.owner ?? ''}|${draft.jobId}` })) as Draft[]
}
const writeDrafts = (drafts: Draft[]) => write(DRAFT_KEY, drafts.length ? drafts : null)
type DraftKey = Pick<Draft, 'id'>
export const sameDraft = (a: DraftKey, b: DraftKey) => a.id === b.id
/** Removes drafts, writing only when there is something to remove: each write wakes the other windows. */
const removeDrafts = (gone: (draft: Draft) => boolean) => { const all = readDrafts(), left = all.filter(draft => !gone(draft)); if (left.length !== all.length) writeDrafts(left) }
export const newDraftId = () => Math.random().toString(36).slice(2)
export const saveDraft = (draft: Draft) => writeDrafts([draft, ...readDrafts().filter(other => !sameDraft(other, draft))])
export const dropDraft = (draft: DraftKey) => removeDrafts(other => sameDraft(other, draft))
/** Drops every copy of text the engine now has. */
export const dropSavedText = (jobId: string, rows: Segment[]) => removeDrafts(draft => draft.jobId === jobId && sameTranscript(draft.segments, rows))
/** Drops the drafts of a deleted transcript, except one that another open window is still editing. */
export async function dropDraftsOf(jobId: string) {
  removeDrafts(draft => draft.jobId === jobId && windowOf(draft) === WINDOW)
  const abandoned = await abandonedDrafts()
  removeDrafts(draft => draft.jobId === jobId && abandoned.some(other => sameDraft(other, draft)))
}
/** Whether a recovered draft is still there to offer. Another window may have restored, saved or discarded it since. */
export const stillOffered = (draft: Draft) => windowOf(draft) === WINDOW || readDrafts().some(other => sameDraft(other, draft) && other.owner === draft.owner)
/** Calls back when another window changes the drafts. */
export function watchDrafts(changed: () => void) {
  const listen = (event: StorageEvent) => { if (event.key === DRAFT_KEY || event.key === null) changed() }
  window.addEventListener('storage', listen)
  return () => window.removeEventListener('storage', listen)
}

// Each open window holds a lock for as long as it lives, even through a crash, so a draft can be told from one still being edited.
const LOCK = 'sttStudio.window:', WINDOW = Math.random().toString(36).slice(2)
const windowOf = (draft: Draft) => draft.owner?.split('/')[0] ?? ''
export const editorId = (kind: string) => `${WINDOW}/${kind}`
if (typeof navigator !== 'undefined' && navigator.locks) void navigator.locks.request(LOCK + WINDOW, () => new Promise(() => {})).catch(() => {})
const awaited = new Set<string>()
/** Drafts whose window has closed: nothing else will save them. `onClosed` runs when a window that still has one closes. */
export async function abandonedDrafts(onClosed?: () => void): Promise<Draft[]> {
  const held = await navigator.locks?.query().catch(() => null)
  const open = new Set([WINDOW, ...(held?.held ?? []).flatMap(lock => lock.name?.startsWith(LOCK) ? [lock.name.slice(LOCK.length)] : [])])
  const all = readDrafts()
  // The next window gets the focus before a closed one has let go of its lock, so asking once would miss it.
  if (onClosed) for (const id of new Set(all.map(windowOf))) {
    if (id === WINDOW || !open.has(id) || awaited.has(id)) continue
    awaited.add(id)
    void navigator.locks.request(LOCK + id, () => { awaited.delete(id) }).then(onClosed, () => awaited.delete(id))
  }
  return all.filter(draft => !open.has(windowOf(draft)))
}

export const projectKey = (id: string) => `project:${id}`
export const projectOf = (jobId: string) => jobId.startsWith('project:') ? jobId.slice('project:'.length) : undefined

// Speaker names the engine has not accepted yet, per job. They are sent again on the next visit.
type WaitingNames = Record<string, Record<string, string>>
export function readWaitingNames(): WaitingNames {
  const saved = read(NAMES_KEY)
  return saved && typeof saved === 'object' && !Array.isArray(saved) ? Object.fromEntries(Object.entries(saved).filter(([, names]) => names && typeof names === 'object' && Object.values(names).every(name => typeof name === 'string'))) as WaitingNames : {}
}
export function keepWaitingName(jobId: string, label: string, name: string) { const all = readWaitingNames(); write(NAMES_KEY, { ...all, [jobId]: { ...all[jobId], [label]: name } }) }
/** Forgets the names just sent, but not one typed again since. */
export function dropWaitingNames(jobId: string, sent: Record<string, string>) {
  const all = readWaitingNames()
  if (!all[jobId]) return
  const left = Object.fromEntries(Object.entries(all[jobId]).filter(([label, name]) => name !== sent[label]))
  if (Object.keys(left).length) all[jobId] = left; else delete all[jobId]
  write(NAMES_KEY, Object.keys(all).length ? all : null)
}

export type RunningJob = { id: string; language: string }
export function readRunningJob(): RunningJob | null { const saved = read(RUNNING_KEY); return saved && typeof saved.id === 'string' && saved.id ? { id: saved.id, language: String(saved.language ?? '') } : null }
export const writeRunningJob = (job: RunningJob | null) => write(RUNNING_KEY, job)
