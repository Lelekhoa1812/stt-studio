import type { SpeakerSupport } from '@/components/SpeakerLabelOption'
import { capabilitiesOf } from '@/lib/models'
import type { Engine } from '@/lib/useEngine'
import type { RunOptions } from '@/lib/useRunSettings'

/** What the selected model can do, and so what a run actually sends. */
export function modelChoice({ settings, translate }: RunOptions, { models, loadedModels, speakerSupport }: Engine) {
  const { model, compute } = settings
  const selectedModel = models.find(item => item.id === model)
  const selectedRuntime = selectedModel?.runtime || 'faster-whisper'
  const caps = capabilitiesOf(selectedModel)
  // Speaker labels match segment times, so an untimed runtime (MLX) cannot offer them.
  const timedSegments = caps.timedSegments ?? selectedRuntime !== 'mlx-audio'
  const effectiveSpeakerSupport: SpeakerSupport = timedSegments ? speakerSupport
    : { checked: true, available: false, reason: 'Speaker labels need timed segments. The MLX runtime returns one untimed segment, so choose a faster-whisper model.' }
  const effectiveCompute = caps.computeTypes ? compute : 'native'
  const task = translate && caps.translation ? 'translate' : 'transcribe'
  const modelIsLoaded = loadedModels.some(item => item.model === model && item.compute_type === effectiveCompute
    && (item.runtime || 'faster-whisper') === selectedRuntime)
  // Doubtful words come from faster-whisper's word probabilities; other runtimes give none.
  const canMarkUnsure = selectedRuntime === 'faster-whisper'
  return { canMarkUnsure, selectedRuntime, caps, effectiveSpeakerSupport, effectiveCompute, task, modelIsLoaded }
}
export type ModelChoice = ReturnType<typeof modelChoice>
