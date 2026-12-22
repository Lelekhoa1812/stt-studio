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
// projectKey() as its jobId and also carries speaker names, because a project keeps those itself.
export type Draft = { names?: Record<string, string>; jobId: string; baseline: Segment[]; segments: Segment[]; savedAt: number; editedAt?: number | null }
// One draft per job, so recovering one transcript never costs another its edits. Older versions stored a single draft.
export function readDrafts(): Draft[] {
  const saved = read(DRAFT_KEY)
  return (Array.isArray(saved) ? saved : [saved]).filter(draft => draft && typeof draft.jobId === 'string' && draft.jobId && Array.isArray(draft.segments) && Array.isArray(draft.baseline) && (draft.names || !sameTranscript(draft.segments, draft.baseline))) as Draft[]
}
const writeDrafts = (drafts: Draft[]) => write(DRAFT_KEY, drafts.length ? drafts : null)
export const saveDraft = (draft: Draft) => writeDrafts([draft, ...readDrafts().filter(other => other.jobId !== draft.jobId)])
export const dropDraft = (jobId: string) => writeDrafts(readDrafts().filter(draft => draft.jobId !== jobId))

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
