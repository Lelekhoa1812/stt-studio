import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { defaultCapabilities, mockHealthAndModels } from './helpers'

const segments = [{ start: 0, end: 2, text: 'hello there' }, { start: 2, end: 4, text: 'second line' }]
const french = { mode: 'translation', language: 'fr', model: 'nvidia/test', source_digest: 'out-of-date', items: [{ start: 0, end: 2, text: 'bonjour' }] }

async function open(page: Page, extra: Record<string, unknown> = {}, ai = true, reply?: Parameters<Page['route']>[1]) {
  const job = { id: 'a', filename: 'alpha.wav', status: 'completed', created_at: 1_795_000_000, model: 'small', language: null, info: {}, tags: [], segments, ai_results: [], ...extra }
  await mockHealthAndModels(page)
  await page.route('**/api/capabilities', route => route.fulfill({ json: { ...defaultCapabilities, translation_languages: { fr: 'French', de: 'German' }, ai: { ...defaultCapabilities.ai, available: ai, reason: ai ? null : 'No NVIDIA key is configured.' } } }))
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: 1, batches: 0, bytes: 10 } }))
  await page.route(/\/api\/jobs\?/, route => route.fulfill({ json: { jobs: [job], total: 1 } }))
  await page.route('**/api/jobs/a', route => route.fulfill({ json: job }))
  if (reply) await page.route('**/api/jobs/a/translation', reply)
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await page.locator('.history-open').click()
  await page.locator('.translation summary').click()
}

test('translates when asked, then copies and downloads the lines', async ({ page }) => {
  const asked: unknown[] = []
  let rendered: any
  const reply: Parameters<Page['route']>[1] = route => {
    asked.push(route.request().postDataJSON())
    return route.fulfill({ json: { ...french, language: 'de', source_digest: undefined, items: [{ start: 0, end: 2, text: 'hallo' }, { start: 2, end: 4, text: 'zweite Zeile' }] } })
  }
  await open(page, {}, true, reply)
  await page.route('**/api/render', route => { rendered = route.request().postDataJSON(); return route.fulfill({ body: 'SRT-BODY', contentType: 'application/x-subrip' }) })
  await expect(page.getByText('to NVIDIA NIM. Saved translations')).toBeVisible()
  expect(asked).toEqual([])
  await page.getByRole('combobox', { name: 'Translation language' }).selectOption('de')
  await page.getByRole('button', { name: 'Translate', exact: true }).click()
  await expect(page.getByRole('list', { name: 'Translated lines' })).toContainText('00:00:02zweite Zeile')
  expect(asked).toEqual([{ language: 'de' }])
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download translation as SRT' }).click()])
  expect(file.suggestedFilename()).toBe('alpha (German).srt')
  expect(readFileSync(await file.path(), 'utf8')).toBe('SRT-BODY')
  expect(rendered.format).toBe('srt')
  expect(rendered.segments[1]).toEqual({ start: 2, end: 4, text: 'zweite Zeile' })
})

test('keeps a translation the engine could not save on screen and says so', async ({ page }) => {
  const warning = 'The translation could not be saved on this computer. Copy or download it now.'
  await open(page, {}, true, route => route.fulfill({ json: { ...french, source_digest: undefined, saved: false, warning } }))
  await page.getByRole('combobox', { name: 'Translation language' }).selectOption('fr')
  await page.getByRole('button', { name: 'Translate', exact: true }).click()
  await expect(page.getByRole('list', { name: 'Translated lines' })).toContainText('bonjour')
  await expect(page.locator('.translation').getByRole('alert')).toContainText(warning)
  await expect(page.locator('.translation summary')).not.toContainText('saved')
})

test('shows a saved translation without asking again and flags it when out of date', async ({ page }) => {
  await open(page, { ai_results: [french] })
  await expect(page.getByRole('list', { name: 'Translated lines' })).toContainText('bonjour')
  await expect(page.getByText('The transcript has changed since this was translated.')).toBeVisible()
  await expect(page.getByRole('radio', { name: 'Off' })).toHaveAttribute('aria-checked', 'true')
})

for (const [status, detail] of [[409, 'This translation is already running'], [502, 'NVIDIA NIM timed out'], [503, 'No NVIDIA NIM key is configured']] as const) {
  test(`shows the engine's ${status} message`, async ({ page }) => {
    await open(page, {}, true, route => route.fulfill({ status, json: { detail } }))
    await page.getByRole('combobox', { name: 'Translation language' }).selectOption('fr')
    await page.getByRole('button', { name: 'Translate', exact: true }).click()
    await expect(page.locator('.translation').getByRole('alert')).toHaveText(detail)
  })
}

test('is disabled with the reason when AI is unavailable', async ({ page }) => {
  await open(page, {}, false)
  await page.getByRole('combobox', { name: 'Translation language' }).selectOption('fr')
  await expect(page.getByRole('button', { name: 'Translate', exact: true })).toBeDisabled()
  await expect(page.locator('.translation').getByText('No NVIDIA key is configured.')).toBeVisible()
})
