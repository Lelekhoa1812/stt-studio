import { expect, test } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

const job = { id: 'a', filename: 'alpha.wav', status: 'completed', created_at: 1_795_000_000, model: 'small', language: null, info: {}, tags: [], segments: [{ start: 0, end: 2, text: 'hello there' }], ai_results: [] }

test('on a phone, opening a saved transcript brings it into view and nothing scrolls sideways', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await mockHealthAndModels(page)
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: 1, batches: 0, bytes: 10 } }))
  await page.route(/\/api\/jobs\?/, route => route.fulfill({ json: { jobs: [job], total: 1 } }))
  await page.route('**/api/jobs/a', route => route.fulfill({ json: job }))
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await page.locator('.history-open').click()
  await expect(page.getByRole('heading', { name: 'Saved transcript', exact: true })).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
})
