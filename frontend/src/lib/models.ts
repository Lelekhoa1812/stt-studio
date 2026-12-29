export type ModelCapabilities = { computeTypes?: boolean; beamSize?: boolean; vad?: boolean; initialPrompt?: boolean; languageHint?: string; timedSegments?: boolean; translation?: boolean; hosted?: boolean; approximateTimes?: boolean }
export type Model = { id: string; name: string; description?: string; loaded?: boolean; cached?: boolean; size?: string; family?: string; publisher?: string; family_publisher?: string; publisher_slug?: string; publisher_url?: string; source_url?: string; license?: string; runtime?: string; languages?: string; capabilities?: ModelCapabilities }

export const REPOSITORY_ID = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/

export const presets: Model[] = [
  { id: 'large-v3', name: 'Large v3', description: 'Best accuracy · 3 GB', size: '3 GB' },
  { id: 'medium', name: 'Medium', description: 'Balanced · 1.5 GB', size: '1.5 GB' },
  { id: 'small', name: 'Small', description: 'Quick · 500 MB', size: '500 MB' },
  { id: 'base', name: 'Base', description: 'Lightweight · 150 MB', size: '150 MB' },
]

// Whisper defaults apply until the API says otherwise, so older responses keep working.
export const capabilitiesOf = (model?: Model) => ({ computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes', translation: (model?.runtime ?? 'faster-whisper') === 'faster-whisper', ...model?.capabilities })

export function modelList(payload: any): Model[] {
  const rows = Array.isArray(payload) ? payload : payload.models ?? payload.available_models ?? payload.items ?? []
  return rows.map((m: any) => typeof m === 'string' ? { id: m, name: m } : ({ id: m.id ?? m.name ?? m.model, name: m.display_name ?? m.label ?? m.name ?? m.id ?? m.model, description: m.description ?? m.size, loaded: Boolean(m.loaded ?? m.is_loaded), cached: Boolean(m.cached), size: m.size, family: m.family, publisher: m.publisher, family_publisher: m.family_publisher, publisher_slug: m.publisher_slug, publisher_url: m.publisher_url, source_url: m.source_url, license: m.license, runtime: m.runtime, languages: m.languages, capabilities: m.capabilities }))
}

export function customModel(id: string): Model {
  const owner = id.split('/')[0]
  return { id, name: id, family: 'custom CTranslate2', runtime: 'faster-whisper', publisher: owner, publisher_slug: owner, publisher_url: `https://huggingface.co/${owner}`, source_url: `https://huggingface.co/${id}` }
}
