import { useCallback, useEffect, useRef, useState } from 'react'
import type { AiProvider, AiProviderId, AiSupport } from '@/components/AiModes'
import { type SpeakerSupport, UNKNOWN_SPEAKER_SUPPORT } from '@/components/SpeakerLabelOption'
import { api, sendJson } from '@/lib/api'
import { prettyError, type EngineLimits } from '@/lib/jobs'
import type { MediaCaps } from '@/lib/mediaAccept'
import { customModel, modelList, presets, REPOSITORY_ID, type Model } from '@/lib/models'
import { savedModel } from '@/lib/session'
import type { RunOptions } from '@/lib/useRunSettings'

type LoadedModel = { model: string; compute_type: string; runtime?: string }

const DEFAULT_ORDER = ['small', 'medium', 'large-v3-turbo', 'large-v3', 'base', 'tiny']

// The downloaded model to start on when "small" is not downloaded: a familiar Whisper size first, then anything on disk.
function downloadedDefault(available: Model[]): string | undefined {
  const cached = available.filter(item => item.cached)
  return (DEFAULT_ORDER.map(id => cached.find(item => item.id === id)).find(Boolean)
    ?? cached.find(item => (item.runtime || 'faster-whisper') === 'faster-whisper') ?? cached[0])?.id
}

/** What the local engine reports: health, models and capabilities, refreshed every 15 seconds. */
export function useEngine(options: RunOptions, setError: (message: string) => void) {
  const { startModel, customModelsRef, setSettings, changeSettings } = options
  const [health, setHealth] = useState<'checking'|'online'|'offline'>('checking')
  const [models, setModels] = useState<Model[]>(() => [
    ...presets.map(m => ({ ...m })),
    ...(!startModel || presets.some(m => m.id === startModel.id) ? [] : [startModel.custom ? customModel(startModel.id) : { id: startModel.id, name: startModel.id }]),
  ])
  const [modelsError, setModelsError] = useState(''), [computeTypes, setComputeTypes] = useState(['int8','float16','float32'])
  const [loadedModels, setLoadedModels] = useState<LoadedModel[]>([])
  const [mediaCaps, setMediaCaps] = useState<MediaCaps | null>(null), [engineLimits, setEngineLimits] = useState<EngineLimits | null>(null)
  const [languages, setLanguages] = useState<string[]>(), [activeJobs, setActiveJobs] = useState<number | null>(null)
  const [translationLanguages, setTranslationLanguages] = useState<Record<string, string>>({})
  const [speakerSupport, setSpeakerSupport] = useState<SpeakerSupport>(UNKNOWN_SPEAKER_SUPPORT)
  const [aiSupport, setAiSupport] = useState<AiSupport>({ checked: false, available: false, reason: null })
  const [aiProvider, setAiProvider] = useState<AiProvider>({ id: 'nvidia', label: 'NVIDIA NIM' })

  const defaultPicked = useRef(false)

  const refresh = useCallback(async () => {
    try {
      const data: any = await api('/api/health')
      setHealth(data.status === 'ok' ? 'online' : 'offline'); setActiveJobs(typeof data.active_jobs === 'number' ? data.active_jobs : null)
    } catch { setHealth('offline') }
    try {
      const data: any = await api('/api/models')
      const loaded: LoadedModel[] = Array.isArray(data.loaded_models) ? data.loaded_models : []
      const available = modelList(data)
      setLoadedModels(loaded)
      if (!available.length) available.push(...presets.map(m=>({...m})))
      // The remembered model can be gone, for example when its runtime was removed. Then the usual default applies.
      if (startModel && !startModel.custom && !available.some(item => item.id === startModel.id)) {
        setSettings(current => current.model === startModel.id ? { ...current, model: 'small' } : current)
      }
      // A first visit starts on "small". If that is not downloaded but another model is, start there, so it works offline.
      if (!defaultPicked.current && !startModel && !savedModel()) {
        const ready = downloadedDefault(available)
        if (ready) setSettings(current => current.model === 'small' ? { ...current, model: ready } : current)
      }
      defaultPicked.current = true
      setModels([...available, ...customModelsRef.current.filter(custom => !available.some(item => item.id === custom.id))])
      if (Array.isArray(data.compute_types) && data.compute_types.length) setComputeTypes(data.compute_types)
      setModelsError('')
    } catch (e) { setModelsError(prettyError(e)) }
    try {
      const data: any = await api('/api/capabilities')
      const speakers = data.diarization, ai = data.ai
      setSpeakerSupport({ checked: true, available: Boolean(speakers?.available),
        reason: speakers?.reason || (speakers?.available ? null : 'Speaker labels are not available on this server.') })
      setAiSupport({ checked: true, available: Boolean(ai?.available), reason: ai?.reason || (ai?.available ? null : 'AI modes are not available on this server.') })
      if (ai?.provider === 'nvidia' || ai?.provider === 'freerouter') setAiProvider({ id: ai.provider, label: String(ai.label || 'NVIDIA NIM') })
      setMediaCaps({ accepted_extensions: data.accepted_extensions, accepts_any_ffmpeg_decodable_media: data.accepts_any_ffmpeg_decodable_media })
      if (data.translation_languages && typeof data.translation_languages === 'object') setTranslationLanguages(data.translation_languages)
      setEngineLimits(data.limits ?? null); if (Array.isArray(data.languages)) setLanguages(data.languages)
    } catch {
      setSpeakerSupport({ checked: true, available: false, reason: 'Could not read speaker label support from the local engine.' })
      setAiSupport({ checked: true, available: false, reason: 'Could not read AI mode support from the local engine.' })
    }
  }, [startModel])
  useEffect(() => { refresh(); const id = window.setInterval(refresh, 15000); return () => window.clearInterval(id) }, [refresh])
  // Saves the switch on the engine, then reads capabilities back so the panels show what the engine now uses.
  const changeAiProvider = useCallback(async (id: AiProviderId) => {
    try { await api('/api/ai/provider', sendJson('PUT', { provider: id })); await refresh() }
    catch (e) { setError(prettyError(e)) }
  }, [refresh, setError])
  const beamMax = engineLimits?.beam_size?.[1] ?? 20
  useEffect(() => { setSettings(current => current.beam > beamMax ? { ...current, beam: beamMax } : current) }, [beamMax])

  const rememberCustomModel = (id: string) => {
    const entry = customModel(id)
    customModelsRef.current = [...customModelsRef.current.filter(item => item.id !== id), entry]
    setModels(current => current.some(item => item.id === id) ? current : [...current, entry])
  }
  const addCustomModel = (id: string) => {
    if (!REPOSITORY_ID.test(id)) { setError('Enter a Hugging Face owner/repository ID, such as Systran/faster-whisper-large-v3.'); return false }
    rememberCustomModel(id); changeSettings({ model: id }); setError('')
    return true
  }
  return {
    health, translationLanguages, models, modelsError, computeTypes, loadedModels, mediaCaps, languages, speakerSupport, aiSupport, aiProvider, changeAiProvider, refresh, rememberCustomModel, addCustomModel,
    beamMax, maxBatchFiles: engineLimits?.max_batch_files ?? 25,
    engineBusy: activeJobs !== null && engineLimits?.max_active_jobs !== undefined && activeJobs >= engineLimits.max_active_jobs,
  }
}
export type Engine = ReturnType<typeof useEngine>
