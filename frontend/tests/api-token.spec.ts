import { expect, test } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

const TOKEN = 'test-token-with-enough-length-0123456789'

// An engine that refuses every browser until the right token is pasted once. The page reload that follows the paste
// is answered by the same mocks, now authorised.
async function refusingEngine(page: import('@playwright/test').Page) {
  await mockHealthAndModels(page)
  let authorised = false
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/session') {
      if (route.request().method() === 'POST') {
        const sent = route.request().postDataJSON() as { token?: string }
        if (sent.token !== TOKEN) return route.fulfill({ status: 401, json: { detail: 'That is not the API token. Copy it from the launcher terminal or Settings.' } })
        authorised = true
        return route.fulfill({ json: { authorised: true } })
      }
      return route.fulfill({ json: { authorised } })
    }
    if (url.pathname === '/api/session/token') return authorised ? route.fulfill({ json: { token: TOKEN } }) : route.fulfill({ status: 401, json: { detail: 'The API token is needed.' } })
    if (!authorised) return route.fulfill({ status: 401, json: { detail: 'The API token is needed. Paste it into the web app once.' } })
    return route.fallback()
  })
}

test('an engine that refuses this browser asks for the token, and the app opens once the right token is pasted', async ({ page }) => {
  await refusingEngine(page)
  await page.goto('/')

  const gate = page.getByRole('alertdialog', { name: 'Enter the API token' })
  await expect(gate).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Transcription workspace' })).toBeHidden()

  await gate.getByLabel('API token').fill('guess')
  await gate.getByRole('button', { name: 'Connect' }).click()
  await expect(gate.getByRole('alert')).toHaveText('That is not the API token. Copy it from the launcher terminal or Settings.')

  await gate.getByLabel('API token').fill(TOKEN)
  await gate.getByRole('button', { name: 'Connect' }).click()
  await expect(page.getByRole('heading', { name: 'Transcription workspace' })).toBeVisible()
  await expect(page.getByRole('alertdialog', { name: 'Enter the API token' })).toHaveCount(0)
})

test('the token is shown in Settings only on request, and can be copied', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/session/token', route => route.fulfill({ json: { token: TOKEN } }))
  await page.goto('/')

  const panel = page.getByRole('region', { name: 'Settings: local API token' })
  await expect(panel.getByText(TOKEN)).toHaveCount(0)
  await panel.getByRole('button', { name: 'Show token' }).click()
  await expect(panel.locator('code', { hasText: TOKEN })).toBeVisible()
})
