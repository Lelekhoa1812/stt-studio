import type { RunSettings } from '@/components/ConfigPanel'
import type { ModelChoice } from '@/lib/modelChoice'

type Options = { settings: RunSettings; choice: ModelChoice; language: string; labelSpeakers: boolean; markUnsure: boolean; batched: boolean }

/** The form fields that describe a run, shared by a new transcription and a re-run of a kept recording. */
export function appendRunFields(body: FormData, { settings: { model, beam, vad, prompt }, choice, language, labelSpeakers, markUnsure, batched }: Options) {
  const { selectedRuntime, effectiveCompute, caps, effectiveSpeakerSupport, canMarkUnsure, task } = choice
  body.append('model', model); body.append('runtime', selectedRuntime); body.append('compute_type', effectiveCompute)
  if (language !== 'auto') body.append('language', language)
  if (caps.beamSize) body.append('beam_size', String(beam))
  if (caps.vad) body.append('vad_filter', String(vad))
  if (caps.initialPrompt) body.append('initial_prompt', prompt)
  body.append('diarize', String(effectiveSpeakerSupport.available && labelSpeakers))
  if (task === 'translate') body.append('task', task)
  if (markUnsure && canMarkUnsure) body.append('mark_unsure', 'true')
  if (batched && selectedRuntime === 'faster-whisper') body.append('batched', 'true')
}
