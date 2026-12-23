import type { ReactNode } from 'react'
import { AudioLines, X } from 'lucide-react'
import { isActive, type Job } from '@/lib/jobs'
import { cn } from '@/lib/utils'

type Props = { historyOpen: boolean; job: Job | null; viewed: Job | null; running: boolean; done: boolean; error: string }

/** What the transcript panel says when it has no lines. */
export function TranscriptEmpty({ historyOpen, job, viewed, running, done, error }: Props) {
  const state = (title: string, body: ReactNode, orb = '', icon = <AudioLines size={23}/>) =>
    <><div className={cn('empty-orb', orb)}>{icon}</div><h3>{title}</h3><p>{body}</p></>
  if (historyOpen) {
    if (!viewed) return state('Choose a saved transcript', 'Pick one from the list to read, edit or export it here.')
    const status = String(viewed.status ?? '')
    if (status === 'completed') return state('No speech segments found', 'This saved job completed without returning transcript text.')
    return state('Nothing to read yet', isActive(status) ? 'This job has not finished yet. Lines appear here as they are ready.'
      : viewed.error ? String(viewed.error) : 'No transcript text was saved for this job.')
  }
  if (running) return state('Your words are on their way', 'Each line appears here as soon as it is transcribed.')
  if (done) return state('No speech segments found', 'The job completed without returning transcript text.')
  if (job && /failed|error/i.test(job.status)) {
    return state('Transcription didn’t finish', error || job.error || 'Check the local engine and retry.', 'warning-orb', <X size={21}/>)
  }
  return state('Your transcript will appear here', 'Choose or record audio, then transcribe it. You can edit every line, and edits are saved on this Mac.')
}
