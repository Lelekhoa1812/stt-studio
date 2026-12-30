import { expect, test, type Page } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

// Chromium plays a generated tone as the microphone, so no real audio is recorded.
test.use({ permissions: ['microphone'], launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] } })

const TOKEN = 'test-token-with-enough-length-0123456789'

// An engine that answers this browser until `refuseNow` is called. From then on every local call is refused until the token is pasted.
async function engineThatCanRefuse(page: Page) {
  await mockHealthAndModels(page)
  let refuse = false
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/session') {
      if (route.request().method() === 'POST') {
        const sent = route.request().postDataJSON() as { token?: string }
        if (sent.token !== TOKEN) return route.fulfill({ status: 401, json: { detail: 'That is not the API token. Copy it from the launcher terminal or Settings.' } })
        refuse = false
        return route.fulfill({ json: { authorised: true } })
      }
      return route.fulfill({ json: { authorised: !refuse } })
    }
    if (refuse) return route.fulfill({ status: 401, json: { detail: 'The API token is needed. Paste it into the web app once.' } })
    return route.fallback()
  })
  return { refuseNow: () => { refuse = true } }
}

test('a refused request during a live recording keeps the recording running and the app mounted', async ({ page }) => {
  const engine = await engineThatCanRefuse(page)
  await page.goto('/')
  // A marker on the window disappears if the page reloads.
  await page.evaluate(() => { (window as unknown as { marker: number }).marker = 42 })

  await page.getByRole('button', { name: 'Record with the microphone' }).click()
  await expect(page.getByText('Recording', { exact: true })).toBeVisible()
  await expect(page.locator('.record-time')).toHaveText(/00:00:0[1-9]/)

  engine.refuseNow()
  await page.evaluate(() => fetch('/api/capabilities').then(response => response.status))
  const gate = page.getByRole('alertdialog', { name: 'Enter the API token' })
  await expect(gate).toBeVisible()
  // The recorder is still mounted behind the prompt, so the microphone keeps recording.
  // getByRole skips hidden subtrees, so this checks the recorder element itself.
  await expect(page.locator('.recorder.is-recording')).toBeAttached()

  await gate.getByLabel('API token').fill(TOKEN)
  await gate.getByRole('button', { name: 'Connect' }).click()
  await expect(gate).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Transcription workspace' })).toBeVisible()
  expect(await page.evaluate(() => (window as unknown as { marker?: number }).marker)).toBe(42)

  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible()
  await page.getByRole('button', { name: 'Stop recording' }).click()
  await expect(page.locator('.file-copy strong')).toHaveText(/^Recording \d{4}-\d\d-\d\d /)
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeEnabled()
})
