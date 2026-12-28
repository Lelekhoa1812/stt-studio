import type { AiResult } from '@/components/AiModes'
import { normalizeSegments } from '@/lib/transcript'

export type Job = {
  id: string; status: string; progress?: number; segments?: unknown[]; error?: string; ai_results?: AiResult[]
  speaker_names?: Record<string, string>; edited_at?: number | null; has_audio?: boolean; filename?: string | null; [key: string]: unknown
}
export type EngineLimits = { beam_size?: [number, number]; max_batch_files?: number; max_active_jobs?: number }

export const isDone = (status?: string) => /completed|complete|done|succeeded|success|cancelled/i.test(status ?? '')
export const isActive = (status?: string) => /^(queued|running)$/.test(status ?? '')
export const jobRows = (job: Job) => normalizeSegments(job.segments ?? (job.result as any)?.segments ?? (job.transcription as any)?.segments)
export const audioPath = (id: string) => `/api/jobs/${encodeURIComponent(id)}/audio`

export function prettyError(error: unknown) {
  const message = error instanceof Error ? error.message : 'Something went wrong.'
  if (/failed to fetch|networkerror/i.test(message)) return 'Can’t reach the local transcription service. Check that the STT backend is running, then retry.'
  if (/ffmpeg/i.test(message)) return 'Audio decoder unavailable. Install ffmpeg and restart the local service.'
  return message
}
