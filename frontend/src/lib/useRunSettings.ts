import { useRef, useState } from 'react'
import type { RunSettings } from '@/components/ConfigPanel'
import { customModel, type Model } from '@/lib/models'
import { savedDefaultLanguage, saveDefaultLanguage, savedModel, saveModel } from '@/lib/session'

/** The transcription options chosen for the next run. */
export function useRunSettings(setProjectDirty: (dirty: boolean) => void) {
  const [startModel] = useState(savedModel)  // the choice from the last visit
  // The engine does not list custom repositories, so they are kept here and merged back into every refresh.
  const customModelsRef = useRef<Model[]>(startModel?.custom ? [customModel(startModel.id)] : [])
  const [labelSpeakers, setLabelSpeakers] = useState(false), [translate, setTranslate] = useState(false), [keepAudio, setKeepAudio] = useState(false), [markUnsure, setMarkUnsure] = useState(false)
  const [batched, setBatched] = useState(false)
  const [settings, setSettings] = useState<RunSettings>(() => (
    { model: startModel?.id ?? 'small', compute: 'int8', language: savedDefaultLanguage(), beam: 5, vad: true, prompt: '' }))
  const [defaultLanguage, setDefaultLanguage] = useState(savedDefaultLanguage), [languageSaved, setLanguageSaved] = useState(false)
  const changeSettings = (change: Partial<RunSettings>) => {
    if (change.model) saveModel(change.model, customModelsRef.current.some(item => item.id === change.model))
    setSettings(current => ({ ...current, ...change })); setProjectDirty(true)
  }
  const changeLanguage = (next: string) => { changeSettings({ language: next }); setDefaultLanguage(next); saveDefaultLanguage(next); setLanguageSaved(true) }
  const changeTranslate = (value: boolean) => { setTranslate(value); setProjectDirty(true) }
  const languageHint = languageSaved && settings.language === defaultLanguage
    ? (settings.language === 'auto' ? 'Saved as your default. Auto-detect can pick the wrong language.' : 'Saved as your default for later visits.')
    : 'Detected automatically when enabled.'
  return {
    startModel, customModelsRef, settings, setSettings, changeSettings, changeLanguage, defaultLanguage, languageHint,
    labelSpeakers, setLabelSpeakers, translate, setTranslate, changeTranslate, keepAudio, setKeepAudio, markUnsure, setMarkUnsure, batched, setBatched,
  }
}
export type RunOptions = ReturnType<typeof useRunSettings>
