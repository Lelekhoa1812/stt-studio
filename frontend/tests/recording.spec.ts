import { expect, test } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels } from './helpers'

// Chromium plays a generated tone as the microphone, so no real audio is recorded.
test.use({ permissions: ['microphone'], launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] } })

test('records into a file that is ready to transcribe', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Record with the microphone' }).click()
  await expect(page.getByText('Recording', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeDisabled()
  await expect(page.locator('.record-time')).toHaveText('00:00:01')
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.locator('.file-copy strong')).toHaveText(/^Recording \d{4}-\d\d-\d\d \d\d\.\d\d\.(webm|m4a|ogg)$/)
  await expect(page.locator('.audio-track-top')).toContainText(/\/ 00:00:0[1-3]/)
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeEnabled()
})

test('a recording made over unsaved work is kept when the person does not replace the audio', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Record with the microphone' }).click()
  await expect(page.locator('.record-time')).toHaveText('00:00:01')
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.getByRole('dialog')).toContainText('Cancelling also keeps the recording.')
  await page.keyboard.press('Escape')
  const held = page.getByRole('group', { name: 'Unused recording' })
  await expect(held).toBeVisible()
  await expect(page.getByRole('button', { name: 'Record with the microphone' })).toBeDisabled()  // it would replace the held one
  const [file] = await Promise.all([page.waitForEvent('download'), held.getByRole('button', { name: 'Download' }).click()])
  expect(file.suggestedFilename()).toMatch(/^Recording/)
  await held.getByRole('button', { name: 'Use it' }).click()
  await page.getByRole('dialog').getByRole('button', { name: /replace audio/ }).click()
  await expect(page.locator('.file-copy strong')).toHaveText(/^Recording/)
  await expect(held).toHaveCount(0)
})

test('a finished recording warns before it is lost, until it is transcribed', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/jobs', route => route.fulfill({ status: 202, json: { id: 'job-1', status: 'completed', segments: [{ start: 0, end: 1, text: 'hello there' }], info: {}, speaker_names: {} } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Record with the microphone' }).click()
  await expect(page.locator('.record-time')).toHaveText('00:00:01')
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.locator('.file-copy strong')).toHaveText(/^Recording/)
  const asks = () => page.evaluate(() => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented })
  expect(await asks()).toBe(true)
  await page.getByRole('button', { name: 'Remove selected audio' }).click()
  await expect(page.getByRole('dialog')).toContainText('not saved anywhere else')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello there')
  expect(await asks()).toBe(false)
})

test('a recording with no speech found still warns before it is lost', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/jobs', route => route.fulfill({ status: 202, json: { id: 'job-1', status: 'completed', segments: [], info: {}, speaker_names: {} } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Record with the microphone' }).click()
  await expect(page.locator('.record-time')).toHaveText('00:00:01')
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByText('No speech segments found')).toBeVisible()
  expect(await page.evaluate(() => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented })).toBe(true)
})
