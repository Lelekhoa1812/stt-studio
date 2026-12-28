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

test('reopening a transcript reconnects to a translation that is still running', async ({ page }) => {
  const job: Record<string, unknown> = { id: 'a', filename: 'alpha.wav', status: 'completed', created_at: 1_795_000_000, model: 'small', language: null, info: {}, tags: [], segments, ai_results: [], ai_running: ['translation:fr'] }
  await mockHealthAndModels(page)
  await page.route('**/api/capabilities', route => route.fulfill({ json: { ...defaultCapabilities, translation_languages: { fr: 'French', de: 'German' }, ai: { ...defaultCapabilities.ai, available: true, reason: null } } }))
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: 1, batches: 0, bytes: 10 } }))
  await page.route(/\/api\/jobs\?/, route => route.fulfill({ json: { jobs: [job], total: 1 } }))
  let finish = false
  await page.route('**/api/jobs/a', route => {
    if (finish) {
      job.ai_running = []
      job.ai_results = [french]
    }
    return route.fulfill({ json: job })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await page.locator('.history-open').click()
  await expect(page.getByText('Translating into French. This can take a few minutes.')).toBeVisible()
  await expect(page.getByText(/\d+s elapsed/)).toBeVisible()
  finish = true
  await expect(page.getByRole('list', { name: 'Translated lines' })).toContainText('bonjour')
})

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

test('a translation shows the token counts NVIDIA NIM returned', async ({ page }) => {
  await open(page, { ai_results: [{ ...french, source_digest: undefined, usage: { prompt_tokens: 11, completion_tokens: 4, total_tokens: 15 } }] })
  await expect(page.getByText('NVIDIA NIM used 11 prompt tokens and 4 completion tokens (15 total).')).toBeVisible()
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

test('a failed translation can be retried', async ({ page }) => {
  let calls = 0
  await open(page, {}, true, route => {
    calls += 1
    if (calls === 1) return route.fulfill({ status: 502, json: { detail: 'NVIDIA NIM timed out' } })
    return route.fulfill({ json: { ...french, source_digest: undefined } })
  })
  await page.getByRole('combobox', { name: 'Translation language' }).selectOption('fr')
  await page.getByRole('button', { name: 'Translate', exact: true }).click()
  await expect(page.locator('.translation').getByRole('alert')).toHaveText('NVIDIA NIM timed out')
  await page.getByRole('button', { name: 'Retry translation' }).click()
  await expect(page.getByRole('list', { name: 'Translated lines' })).toContainText('bonjour')
  expect(calls).toBe(2)
})

test('is disabled with the reason when AI is unavailable', async ({ page }) => {
  await open(page, {}, false)
  await page.getByRole('combobox', { name: 'Translation language' }).selectOption('fr')
  await expect(page.getByRole('button', { name: 'Translate', exact: true })).toBeDisabled()
  await expect(page.locator('.translation').getByText('No NVIDIA key is configured.')).toBeVisible()
})

test('cancelling a pending translation aborts the request and a late result is never shown', async ({ page }) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const requestErrors: string[] = []
  let cancelled = 0
  page.on('requestfailed', request => {
    if (/\/api\/jobs\/[^/]+\/translation$/.test(new URL(request.url()).pathname)) {
      requestErrors.push(request.failure()?.errorText ?? 'unknown')
    }
  })
  await open(page, {}, true, async route => {
    await gate
    try { await route.fulfill({ json: french }) } catch { /* the page already aborted this request */ }
  })
  await page.route('**/api/jobs/*/translation/cancel', route => {
    cancelled += 1
    return route.fulfill({ json: { cancelled: true } })
  })
  await page.getByRole('combobox', { name: 'Translation language' }).selectOption('fr')
  await page.getByRole('button', { name: 'Translate', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Translating into French' })).toBeVisible()
  await page.getByRole('button', { name: 'Cancel translation' }).click()
  await expect.poll(() => requestErrors).toEqual(['net::ERR_ABORTED'])
  expect(cancelled).toBe(1)
  release()
  await expect(page.getByRole('list', { name: 'Translated lines' })).toHaveCount(0)
  await expect(page.locator('.translation').getByRole('alert')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Translate', exact: true })).toBeEnabled()
})
