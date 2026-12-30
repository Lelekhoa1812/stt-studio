import { expect, test } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels } from './helpers'

const warnings = [
  { code: 'uncertain_language', message: 'The language is uncertain: the best guess was Hungarian (27%). Choose the language and transcribe again if the text looks wrong.' },
  { code: 'sparse_text', start: 0, end: 20, message: 'Very little text for the speech between 0:00 and 0:20. Words may be missing: listen to that part, or try a larger model.' },
]

test('sends batched mode only when chosen and shows the engine warnings at 320px', async ({ page }) => {
  await mockHealthAndModels(page)
  const bodies: string[] = []
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    bodies.push(route.request().postData() || '')
    await route.fulfill({ status: 202, json: { id: 'job-q', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-q', route => route.fulfill({ json: { id: 'job-q', status: 'completed',
    segments: [{ start: 0, end: 20, text: 'for votre aide.' }], info: { language: 'hu', duration: 20, warnings } } }))
  await page.setViewportSize({ width: 320, height: 800 })
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('checkbox', { name: 'Batched mode' }).check()
  await expect(page.locator('#batched-hint')).toContainText('can drop words there: in our 20-minute test it was less accurate')
  await expect(page.getByRole('switch', { name: 'Voice activity detection' })).toBeHidden()
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  const note = page.getByRole('note').filter({ hasText: 'Check this transcript.' })
  await expect(note).toContainText('Hungarian (27%)')
  await expect(note).toContainText('Words may be missing')
  expect(bodies[0]).toMatch(/name="batched"\r\n\r\ntrue/)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
})

const offered = [
  { id: 'small', name: 'Small', cached: false },
  { id: 'base', name: 'Base', cached: false },
  { id: 'tiny', name: 'Tiny', cached: true },
]

test('a Qwen transcript shows that its times are approximate', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [],
      models: [
        { id: 'small', name: 'Small', family: 'Whisper', runtime: 'faster-whisper', capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' } },
        { id: 'mlx-community/Qwen3-ASR-0.6B-8bit', name: 'Qwen3-ASR 0.6B · MLX 8-bit', family: 'Qwen3-ASR (MLX conversion)', runtime: 'mlx-audio',
          capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: true, languageHint: 'names', approximateTimes: true } },
      ] },
  }))
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    await route.fulfill({ status: 202, json: { id: 'job-qwen-warn', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-qwen-warn', route => route.fulfill({ json: {
    id: 'job-qwen-warn', status: 'completed',
    segments: [{ start: 0, end: 4, text: 'Hello from STT Studio.' }],
    info: { language: 'en', duration: 4, warnings: [{
      code: 'approximate_times',
      message: 'Times are approximate: this model gives none, so each line takes the times of the speech between pauses that it was made from. Check them by ear before using them as subtitles.',
    }] },
  } }))
  await page.goto('/')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('mlx-community/Qwen3-ASR-0.6B-8bit')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  const note = page.getByRole('note').filter({ hasText: 'Check this transcript.' })
  await expect(note).toContainText('Times are approximate')
})

test('a first visit starts on a downloaded model when small is not downloaded', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/models', route => route.fulfill({ json: { models: offered, loaded_models: [], compute_types: ['int8'] } }))
  await page.goto('/')
  const choice = page.getByRole('combobox', { name: /^Model/ })
  await expect(choice).toHaveValue('tiny')
  // A choice the person made is kept, downloaded or not.
  await choice.selectOption('base')
  await page.reload()
  await expect(choice).toContainText('Tiny')
  await expect(choice).toHaveValue('base')
})
