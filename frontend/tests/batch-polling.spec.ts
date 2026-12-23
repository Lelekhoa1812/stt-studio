import { expect, test, type Page } from '@playwright/test'
import { mockHealthAndModels, syntheticWav } from './helpers'

const running = { id: 'batch-1', total: 1, done: false, counts: { running: 1 }, jobs: [{ id: 'job-1', filename: 'a.wav', status: 'running', progress: 10 }] }

async function startBatch(page: Page) {
  await page.route('**/api/batches', route => route.request().method() === 'POST' ? route.fulfill({ status: 202, json: running }) : route.fallback())
  await page.goto('/')
  await page.getByLabel('Batch audio files').setInputFiles({ name: 'a.wav', mimeType: 'audio/wav', buffer: syntheticWav() })
  await page.getByRole('button', { name: 'Start batch (1)' }).click()
}

test.beforeEach(async ({ page }) => {
  await mockHealthAndModels(page)
})

test('a batch deleted elsewhere is dropped with a message and no longer polled', async ({ page }) => {
  let polls = 0
  await page.route(/\/api\/batches\/batch-1(\?|$)/, route => { polls++; return route.fulfill({ status: 404, json: { detail: 'Batch not found' } }) })
  await startBatch(page)

  await expect(page.locator('.batch-panel').getByRole('alert')).toContainText('This batch no longer exists')
  await expect(page.getByRole('button', { name: 'Choose audio files for the batch' })).toBeVisible()
  await expect(page.locator('.batch-status')).toHaveCount(0)
  await page.waitForTimeout(3000)
  expect(polls).toBe(1)
})

test('status reads that keep failing slow down, then recover', async ({ page }) => {
  let polls = 0, failing = true
  await page.route(/\/api\/batches\/batch-1(\?|$)/, route => {
    polls++
    return failing ? route.fulfill({ status: 500, json: { detail: 'The engine is unwell' } }) : route.fulfill({ json: { ...running, progress: 20 } })
  })
  await startBatch(page)

  await expect(page.locator('.batch-panel').getByRole('alert')).toContainText('The engine is unwell')
  await page.waitForTimeout(7000)
  expect(polls).toBeLessThanOrEqual(3)  // a fixed 1.2 s interval would have made six or more
  failing = false
  await expect(page.locator('.batch-panel').getByRole('alert')).toHaveCount(0, { timeout: 20_000 })
})
