// What this browser remembers between visits: the default language, a running job, and edits not yet saved to the engine.
import { isLanguageCode } from './languages'
import { sameTranscript, type Segment } from './transcript'

const LANGUAGE_KEY = 'sttStudio.defaultLanguage', DRAFT_KEY = 'sttStudio.draft', RUNNING_KEY = 'sttStudio.runningJob', NAMES_KEY = 'sttStudio.speakerNames'

function read(key: string): any { try { return JSON.parse(window.localStorage.getItem(key) || 'null') } catch { return null } }
function write(key: string, value: unknown) { try { if (value === null) window.localStorage.removeItem(key); else window.localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage is full or blocked */ } }

export function savedDefaultLanguage(): string {
  try { const saved = window.localStorage.getItem(LANGUAGE_KEY); if (saved && isLanguageCode(saved)) return saved } catch { /* blocked */ }
  return 'auto'
}
export function saveDefaultLanguage(code: string) { try { window.localStorage.setItem(LANGUAGE_KEY, code) } catch { /* blocked */ } }

// The transcript as the engine or the saved project last had it (baseline) and the edits on top of it. A project's draft uses
// projectKey() as its jobId and also carries speaker names, because a project keeps those itself. `editedAt` is the save the
// edits were made on: the engine's edit time, or the project's savedAt. `owner` is the editor that wrote it.
export type Draft = { owner?: string; names?: Record<string, string>; jobId: string; baseline: Segment[]; segments: Segment[]; savedAt: number; editedAt?: number | null }
// One draft per transcript and editor, so neither another transcript, another window nor History can replace it. Older
// versions stored a single draft without an owner.
export function readDrafts(): Draft[] {
  const saved = read(DRAFT_KEY)
  return (Array.isArray(saved) ? saved : [saved]).filter(draft => draft && typeof draft.jobId === 'string' && draft.jobId && Array.isArray(draft.segments) && Array.isArray(draft.baseline) && (draft.names || !sameTranscript(draft.segments, draft.baseline))) as Draft[]
}
const writeDrafts = (drafts: Draft[]) => write(DRAFT_KEY, drafts.length ? drafts : null)
type DraftKey = Pick<Draft, 'jobId' | 'owner'>
export const sameDraft = (a: DraftKey, b: DraftKey) => a.jobId === b.jobId && a.owner === b.owner
export const saveDraft = (draft: Draft) => writeDrafts([draft, ...readDrafts().filter(other => !sameDraft(other, draft))])
export const dropDraft = (draft: DraftKey) => writeDrafts(readDrafts().filter(other => !sameDraft(other, draft)))
export const dropDraftsOf = (jobId: string) => writeDrafts(readDrafts().filter(draft => draft.jobId !== jobId))
/** Drops every copy of text the engine now has. */
export const dropSavedText = (jobId: string, rows: Segment[]) => { const all = readDrafts(), left = all.filter(draft => draft.jobId !== jobId || !sameTranscript(draft.segments, rows)); if (left.length !== all.length) writeDrafts(left) }
/** Hands a recovered draft to the editor that now shows it. */
export const claimDraft = (draft: Draft, owner: string) => { dropDraft(draft); saveDraft({ ...draft, owner }) }

// Each open window holds a lock for as long as it lives, even through a crash, so a draft can be told from one still being edited.
const LOCK = 'sttStudio.window:', WINDOW = Math.random().toString(36).slice(2)
export const editorId = (kind: string) => `${WINDOW}/${kind}`
if (typeof navigator !== 'undefined' && navigator.locks) void navigator.locks.request(LOCK + WINDOW, () => new Promise(() => {})).catch(() => {})
const awaited = new Set<string>()
/** Drafts whose window has closed: nothing else will save them. `onClosed` runs when a window that still has one closes. */
export async function abandonedDrafts(onClosed?: () => void): Promise<Draft[]> {
  const held = await navigator.locks?.query().catch(() => null)
  const open = new Set([WINDOW, ...(held?.held ?? []).flatMap(lock => lock.name?.startsWith(LOCK) ? [lock.name.slice(LOCK.length)] : [])])
  const all = readDrafts(), windowOf = (draft: Draft) => draft.owner?.split('/')[0] ?? ''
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
