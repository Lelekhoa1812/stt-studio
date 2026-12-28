import { expect, test } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels } from './helpers'

// A reply from the server is data. Malformed cited items must not blank the app or print nonsense.
async function openWithReply(page: import('@playwright/test').Page, reply: Record<string, unknown>, mode: string) {
  await mockHealthAndModels(page)
  await page.route('**/api/capabilities', route => route.fulfill({ json: { service: 'stt-studio', ai: { available: true, model: 'm', modes: ['summary', 'action_items'], reason: null } } }))
  await page.route('**/api/jobs', route => route.request().method() === 'POST'
    ? route.fulfill({ status: 202, json: { id: 'job-h', status: 'completed', segments: [{ start: 0.25, end: 1.5, text: 'hello world' }], info: { language: 'en', duration: 3 } } })
    : route.continue())
  await page.route('**/api/jobs/job-h/ai', route => route.fulfill({ json: { mode, text: 'plain fallback', model: 'm', ...reply } }))
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: /Transcribe|Start/i }).first().click()
  await expect(page.locator('.segment-row').first()).toBeVisible()
  await page.getByRole('radio', { name: 'Recap + quotes' }).click()
}

for (const [label, items] of [['null item', [null]], ['object items', { a: 1 }], ['string items', 'abc']] as const) {
  test(`malformed items (${label}) keep the app alive`, async ({ page }) => {
    await openWithReply(page, { items }, 'summary_cited')
    // The reply was applied (the panel shows a result or its own message) and the transcript is still there.
    await expect(page.getByRole('region', { name: 'Recap with quotes result' })).toBeVisible()
    await expect(page.locator('.segment-row').first()).toBeVisible()
  })
}

test('odd start and missing fields render sensibly', async ({ page }) => {
  await openWithReply(page, { items: [
    { statement: 'Negative start', quote: 'hello world', start: -75 },
    { statement: 'Huge start', quote: 'hello world', start: 1e9 },
    { statement: 'No quote', start: 1 },
    { statement: 'x'.repeat(10), quote: '<img src=x onerror=window.__xss=1>', start: 1 },
  ] }, 'summary_cited')
  const panel = page.getByRole('region', { name: 'Recap with quotes result' })
  await expect(panel.getByText('Negative start')).toBeVisible()
  await expect(panel.getByRole('button', { name: /Play from/ })).toHaveCount(2)  // only the two with a valid start
  await expect(panel.locator('blockquote')).toHaveCount(3)
  expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined()
})

test('a grounded reply with unreadable items still says when windows could not be checked', async ({ page }) => {
  await openWithReply(page, { items: 'abc', windows_failed: 1 }, 'summary_cited')
  await expect(page.getByRole('region', { name: 'Recap with quotes result' })).toBeVisible()
  await expect(page.getByText('1 transcript window could not be checked.')).toBeVisible()
})
