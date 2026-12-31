import { expect, test } from '@playwright/test'
import { chooseSyntheticAudio, defaultCapabilities, mockHealthAndModels, syntheticWav } from './helpers'

// Low-severity defects from the 2026-12-31 architecture audit.
const model = 'qwen/qwen4-35b-a3b'
const rows = [{ start: 0, end: 1, text: 'We agreed to ship on Friday.' }]

test.beforeEach(async ({ page }) => {
  await mockHealthAndModels(page)
})

test('cancelling one AI mode leaves another mode that is still running to finish', async ({ page }) => {
  const summary = { mode: 'summary', text: 'Overview: a Friday release.', model, created_at: 1 }
  const job = { id: 'job-two-modes', status: 'completed', segments: rows, info: { language: 'en', duration: 1 }, ai_running: ['summary'] }
  let finished = false
  await page.route('**/api/capabilities', route => route.fulfill({ json: { ...defaultCapabilities, ai: { available: true, model, modes: ['summary', 'action_items'], reason: null } } }))
  await page.route('**/api/jobs', route => route.request().method() === 'POST' ? route.fulfill({ status: 202, json: job }) : route.fallback())
  await page.route('**/api/jobs/job-two-modes', route => route.fulfill({ json: finished ? { ...job, ai_running: [], ai_results: [summary] } : job }))
  await page.route('**/api/jobs/*/ai/cancel', route => route.fulfill({ json: { cancelled: true } }))
  await page.route('**/api/jobs/*/ai', () => { /* the second mode never answers */ })

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Generating summary' })).toBeVisible()
  await page.getByRole('radio', { name: 'Action items' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Generating action items' })).toBeVisible()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()

  finished = true
  await page.getByRole('radio', { name: 'Summary' }).click()
  await expect(page.getByText(summary.text)).toBeVisible()
})

test('a status read sent before Cancel remaining does not bring the cancelled files back', async ({ page }) => {
  const job = (id: string, status: string) => ({ id, filename: `${id}.wav`, status, progress: 0 })
  const batch = (...statuses: string[]) => ({ id: 'batch-1', total: 3, done: false, counts: {}, jobs: statuses.map((status, index) => job('abc'[index], status)) })
  const moved = batch('completed', 'running', 'queued')
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let fullReads = 0, reads = 0
  await page.route('**/api/batches', route => route.request().method() === 'POST' ? route.fulfill({ status: 202, json: batch('running', 'queued', 'queued') }) : route.fallback())
  await page.route('**/api/batches/batch-1/cancel', route => route.fulfill({ json: batch('completed', 'running', 'cancelled') }))
  await page.route(/\/api\/batches\/batch-1(\?|$)/, async route => {
    reads++
    if (route.request().url().includes('segments=false')) {
      if (reads === 1) await route.fulfill({ json: moved })  // later light reads never answer
      return
    }
    fullReads++
    await gate  // this full read was sent before the cancel and answers after it
    await route.fulfill({ json: moved })
  })

  await page.goto('/')
  await page.getByLabel('Batch audio files').setInputFiles(['a.wav', 'b.wav', 'c.wav'].map(name => ({ name, mimeType: 'audio/wav', buffer: syntheticWav() })))
  await page.getByRole('button', { name: 'Start batch (3)' }).click()
  await expect.poll(() => fullReads).toBe(1)
  await page.getByRole('button', { name: 'Cancel remaining' }).click()
  const panel = page.locator('.batch-panel')
  await expect(panel.getByText('Cancelled', { exact: true })).toBeVisible()

  release()
  await page.waitForTimeout(1000)
  await expect(panel.getByText('Cancelled', { exact: true })).toBeVisible()
  await expect(panel.getByText('Waiting', { exact: true })).toHaveCount(0)
})

test('quick requests still time out in a browser without AbortSignal.timeout', async ({ page }) => {
  await page.addInitScript(() => {
    ;(AbortSignal as unknown as { timeout?: unknown }).timeout = undefined
    ;(window as unknown as { __quickRequestMs: number }).__quickRequestMs = 300
  })
  await page.route('**/api/models/cache', () => { /* never answers */ })
  await page.goto('/')
  await expect(page.getByText('The server did not answer in time.', { exact: false }).first()).toBeVisible()
})
