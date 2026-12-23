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
