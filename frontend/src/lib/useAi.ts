import { useEffect, useRef, useState } from 'react'
import type { AiMode, AiResult } from '@/components/AiModes'
import { api, sendJson } from '@/lib/api'
import { isDone, prettyError } from '@/lib/jobs'
import { MAX_SPEAKER_NAME } from '@/lib/projectFile'
import { transcriptDigest } from '@/lib/transcriptDigest'
import { speakerDisplayName } from '@/lib/transcriptExport'
import type { Documents } from '@/lib/useDocuments'
import type { useMessages } from '@/lib/useMessages'

/** AI modes over the transcript on screen, and the speaker names they suggest. */
export function useAi(docs: Documents, { setError, flash }: ReturnType<typeof useMessages>) {
  const { shownJob, panelSegments, panelNames, naming, historyOpen, updateJob, setProjectDirty } = docs
  const [aiMode, setAiMode] = useState<AiMode>('off'), [aiBusy, setAiBusy] = useState<string[]>([])
  const [aiError, setAiError] = useState<{ key: string; message: string } | null>(null)
  // One AbortController per running AI request, keyed like aiBusy, so Cancel can abort the fetch.
  const aiControllers = useRef(new Map<string, AbortController>())
  // The transcript each AI result was written from, this session only. A result loaded from History has no entry; its saved digest is used.
  const aiSourceRef = useRef(new Map<string, string>())
  useEffect(() => { setAiMode('off'); setAiError(null) }, [shownJob?.id])

  const renameSpeaker = (label: string, name: string) => { naming.rename(label, name); if (!historyOpen) setProjectDirty(true) }
  const useSuggestedName = (label: string, name: string) => {
    if (panelSegments.some(s => s.speaker === label) && !(panelNames[label] ?? '').trim()) renameSpeaker(label, name.slice(0, MAX_SPEAKER_NAME))
  }
  const aiReady = Boolean(shownJob?.id) && isDone(shownJob?.status) && panelSegments.length > 0
  const aiKey = (jobId: string, mode: AiMode) => `${jobId}:${mode}`
  const aiResultFor = (mode: AiMode) => shownJob?.ai_results?.find(item => item.mode === mode)
  const aiCurrentKey = shownJob?.id && aiMode !== 'off' ? aiKey(shownJob.id, aiMode) : ''
  // The transcript as the person sees it now, in the shape the AI route receives.
  const aiTranscript = (mode: AiMode) => panelSegments.map(s => ({
    ...(s.speaker ? { speaker: speakerDisplayName(s.speaker, panelNames) } : {}), text: s.text,
    ...(mode === 'summary' || mode === 'action_items' ? {} : { start: s.start }),
  }))
  // A result is stale when the transcript it was written from has since changed (edits, or a speaker renamed).
  const aiStale = (mode: AiMode) => {
    if (mode === 'off' || !shownJob?.id) return false
    const sent = aiSourceRef.current.get(aiKey(shownJob.id, mode))
    if (sent !== undefined) return sent !== JSON.stringify(aiTranscript(mode))
    // A result loaded from History was not sent in this session, so compare with the digest saved with it.
    const digest = aiResultFor(mode)?.source_digest
    return digest !== undefined && digest !== transcriptDigest(aiTranscript(mode))
  }
  const runAi = async (mode: Exclude<AiMode, 'off'>) => {
    const jobId = shownJob?.id
    if (!jobId) return
    const key = aiKey(jobId, mode)
    if (aiBusy.includes(key)) return
    const controller = new AbortController()
    aiControllers.current.set(key, controller)
    setAiBusy(list => [...list, key]); setAiError(null)
    const sent = aiTranscript(mode)
    const sentWith = JSON.stringify(sent)
    try {
      const result = await api<AiResult>(`/api/jobs/${encodeURIComponent(jobId)}/ai`, { ...sendJson('POST', { mode, segments: sent }), signal: controller.signal })
      // A cancelled request must not save its result, even if the response arrived before the abort took effect.
      if (controller.signal.aborted) return
      aiSourceRef.current.set(key, sentWith)
      updateJob(jobId, prev => ({ ...prev, ai_results: [...(prev.ai_results ?? []).filter(item => item.mode !== mode), result] }))
    } catch (e) {
      if (controller.signal.aborted) return
      setAiError({ key, message: prettyError(e) })
    } finally {
      if (aiControllers.current.get(key) === controller) aiControllers.current.delete(key)
      setAiBusy(list => list.filter(item => item !== key))
    }
  }
  // Cancel aborts the in-flight request and drops it: no result, no error, no saved draft.
  const cancelAi = (mode: AiMode) => {
    const jobId = shownJob?.id
    if (mode === 'off' || !jobId) return
    const key = aiKey(jobId, mode)
    const controller = aiControllers.current.get(key)
    if (!controller) return
    aiControllers.current.delete(key)
    controller.abort()
    setAiBusy(list => list.filter(item => item !== key))
  }
  const selectAiMode = (next: AiMode) => {
    // Choosing Off drops a pending request for the mode being left, exactly like Cancel does.
    if (next === 'off' && aiMode !== 'off') cancelAi(aiMode)
    setAiMode(next); setAiError(null)
    if (next === 'off' || !shownJob?.id || aiResultFor(next)) return
    void runAi(next)
  }
  const copyAi = async (text: string) => {
    try { await navigator.clipboard.writeText(text); flash('AI result copied to clipboard.') } catch { setError('Clipboard access was blocked by the browser.') }
  }

  return {
    mode: aiMode, ready: aiReady, result: aiMode === 'off' ? undefined : aiResultFor(aiMode), stale: aiStale(aiMode),
    pending: Boolean(aiCurrentKey) && aiBusy.includes(aiCurrentKey), error: aiCurrentKey && aiError?.key === aiCurrentKey ? aiError.message : '',
    select: selectAiMode, run: () => { if (aiMode !== 'off') void runAi(aiMode) }, cancel: () => cancelAi(aiMode), copy: (text: string) => void copyAi(text),
    renameSpeaker, useSuggestedName,
  }
}
export type Ai = ReturnType<typeof useAi>
