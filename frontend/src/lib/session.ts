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
export function readDraft(): Draft | null {
  const draft = read(DRAFT_KEY)
  return draft && typeof draft.jobId === 'string' && draft.jobId && Array.isArray(draft.segments) && Array.isArray(draft.baseline) && !sameTranscript(draft.segments, draft.baseline) ? draft as Draft : null
}
export const writeDraft = (draft: Draft | null) => write(DRAFT_KEY, draft)

export type RunningJob = { id: string; language: string }
export function readRunningJob(): RunningJob | null { const saved = read(RUNNING_KEY); return saved && typeof saved.id === 'string' && saved.id ? { id: saved.id, language: String(saved.language ?? '') } : null }
export const writeRunningJob = (job: RunningJob | null) => write(RUNNING_KEY, job)
