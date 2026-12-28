import { expect, test, type Page } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

test.use({ permissions: ['microphone'], launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] } })

async function record(page: Page) {
  await mockHealthAndModels(page)
  await page.route('**/api/models/cache', route => route.fulfill({
    json: { models: [{ id: 'small', cached: true, sizeBytes: 500 * 1024 ** 2 }] },
  }))
  await page.route('**/api/live', route => route.fulfill({ json: { segments: [{ start: 0, end: 2, text: 'hello from the microphone' }], language: 'en' } }))
  await page.goto('/')
  await page.getByRole('checkbox', { name: 'Show captions while recording' }).check()
  await page.getByRole('button', { name: 'Record with the microphone' }).click()
}

test('model load, unload and delete stay disabled while recording with captions', async ({ page }) => {
  await record(page)
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Load and warm model/ })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Unload models' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Delete Small files' })).toBeDisabled()
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.getByRole('button', { name: /Load and warm model/ })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Unload models' })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Delete Small files' })).toBeEnabled()
})
