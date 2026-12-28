import { expect, test, type Page } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

// Chromium plays a generated tone as the microphone, so no real audio is recorded.
test.use({ permissions: ['microphone'], launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] } })

async function record(page: Page, live: Parameters<Page['route']>[1]) {
  await mockHealthAndModels(page)
  await page.route('**/api/live', live)  // after the helper, so it takes precedence
  await page.goto('/')
  await page.getByRole('checkbox', { name: 'Show captions while recording' }).check()
  await page.getByRole('button', { name: 'Record with the microphone' }).click()
}

test('shows captions from a WAV of the recording, then stops with it', async ({ page }) => {
  const bodies: Buffer[] = []
  await record(page, route => {
    bodies.push(route.request().postDataBuffer()!)
    return route.fulfill({ json: { segments: [{ start: 0, end: 2, text: 'hello from the microphone' }], language: 'en' } })
  })
  await expect(page.getByRole('region', { name: 'Live captions' })).toContainText('hello from the microphone', { timeout: 15_000 })
  const sent = bodies[0]
  for (const field of ['name="model"', 'name="compute_type"', 'name="runtime"', 'filename="caption.wav"']) expect(sent.toString('latin1')).toContain(field)
  expect(sent.toString('latin1')).not.toContain('name="language"')  // auto detect
  const wav = sent.subarray(sent.indexOf('RIFF'))
  expect(wav.readUInt32LE(24)).toBe(16_000)
  expect(wav.readUInt16LE(22)).toBe(1)
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.getByRole('region', { name: 'Live captions' })).toHaveCount(0)
  await expect(page.locator('.file-copy strong')).toHaveText(/^Recording/)
  const count = bodies.length
  await page.waitForTimeout(4500)
  expect(bodies.length).toBe(count)
})

test('says live caption times are approximate when the model gives none', async ({ page }) => {
  await record(page, route => route.fulfill({ json: { segments: [{ start: 0, end: 2, text: 'hello from the microphone' }], language: 'en', approximate_times: true } }))
  await expect(page.getByRole('region', { name: 'Live captions' })).toContainText('hello from the microphone', { timeout: 15_000 })
  await expect(page.getByText('Times are approximate')).toBeVisible()
})

test('says captions are paused while another transcription runs', async ({ page }) => {
  await record(page, route => route.fulfill({ status: 429, json: { detail: 'busy' } }))
  await expect(page.getByText('Paused while another transcription runs.')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible()
})

test('stops captions after an error and keeps recording', async ({ page }) => {
  let asked = 0
  await record(page, route => { asked++; return route.fulfill({ status: 422, json: { detail: 'The model could not be loaded' } }) })
  await expect(page.getByRole('alert')).toHaveText('The model could not be loaded', { timeout: 15_000 })
  await page.waitForTimeout(4500)
  expect(asked).toBe(1)
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.locator('.file-copy strong')).toHaveText(/^Recording/)
})
