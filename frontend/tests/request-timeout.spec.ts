import { expect, test } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

// A stalled server must produce an error the person can read, not a spinner that never ends.
test('a saved-transcripts request that never answers fails with a readable message', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.addInitScript(() => { (window as unknown as { __quickRequestMs: number }).__quickRequestMs = 400 })
  await page.route('**/api/jobs?*', () => { /* never answers */ })
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: 0, batches: 0, bytes: 0, data_dir: 'data' } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'did not answer in time' })).toBeVisible({ timeout: 5000 })
})
