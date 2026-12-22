// What this browser remembers between visits: the default language, a running job, and edits not yet saved to the engine.
import { isLanguageCode } from './languages'
import { sameTranscript, type Segment } from './transcript'

const LANGUAGE_KEY = 'sttStudio.defaultLanguage', DRAFT_KEY = 'sttStudio.draft', RUNNING_KEY = 'sttStudio.runningJob'

function read(key: string): any { try { return JSON.parse(window.localStorage.getItem(key) || 'null') } catch { return null } }
function write(key: string, value: unknown) { try { if (value === null) window.localStorage.removeItem(key); else window.localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage is full or blocked */ } }

export function savedDefaultLanguage(): string {
  try { const saved = window.localStorage.getItem(LANGUAGE_KEY); if (saved && isLanguageCode(saved)) return saved } catch { /* blocked */ }
  return 'auto'
}
export function saveDefaultLanguage(code: string) { try { window.localStorage.setItem(LANGUAGE_KEY, code) } catch { /* blocked */ } }

// The transcript as the engine last had it (baseline) and the edits on top of it.
export type Draft = { jobId: string; baseline: Segment[]; segments: Segment[]; savedAt: number; editedAt?: number | null }
// One draft per job, so recovering one transcript never costs another its edits. Older versions stored a single draft.
export function readDrafts(): Draft[] {
  const saved = read(DRAFT_KEY)
  return (Array.isArray(saved) ? saved : [saved]).filter(draft => draft && typeof draft.jobId === 'string' && draft.jobId && Array.isArray(draft.segments) && Array.isArray(draft.baseline) && !sameTranscript(draft.segments, draft.baseline)) as Draft[]
}
const writeDrafts = (drafts: Draft[]) => write(DRAFT_KEY, drafts.length ? drafts : null)
export const saveDraft = (draft: Draft) => writeDrafts([draft, ...readDrafts().filter(other => other.jobId !== draft.jobId)])
export const dropDraft = (jobId: string) => writeDrafts(readDrafts().filter(draft => draft.jobId !== jobId))

export type RunningJob = { id: string; language: string }
export function readRunningJob(): RunningJob | null { const saved = read(RUNNING_KEY); return saved && typeof saved.id === 'string' && saved.id ? { id: saved.id, language: String(saved.language ?? '') } : null }
export const writeRunningJob = (job: RunningJob | null) => write(RUNNING_KEY, job)
