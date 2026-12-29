import { expect, test } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

// Icon-only controls are only usable when they keep a name for screen readers and a tooltip for sighted users.
test('every icon-only control in the workspace has an accessible name, a tooltip and an icon', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/models/cache', route => route.fulfill({
    json: { models: [
      { id: 'small', cached: true, sizeBytes: 500 * 1024 ** 2 },
      { id: 'base', cached: false, sizeBytes: null },
    ] },
  }))
  await page.goto('/')
  await expect(page.getByRole('button', { name: 'Show all 2 models' })).toBeVisible()

  const controls = await page.locator('button.icon-only').evaluateAll(buttons => buttons.map(button => ({
    label: button.getAttribute('aria-label') ?? '',
    title: button.getAttribute('title') ?? '',
    hasIcon: Boolean(button.querySelector('svg')),
  })))
  expect(controls.length).toBeGreaterThan(5)
  for (const control of controls) {
    expect(control.label, 'aria-label').not.toBe('')
    expect(control.title, `tooltip for ${control.label}`).not.toBe('')
    expect(control.hasIcon, `icon for ${control.label}`).toBe(true)
  }
})

test('the top bar actions are icons that keep their names', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.goto('/')
  const actions = page.locator('.top-actions')
  await expect(actions.getByRole('button', { name: 'Open project' })).toBeVisible()
  await expect(actions.getByRole('button', { name: 'Import project file' })).toBeVisible()
  await expect(actions.getByRole('button', { name: 'Download project file' })).toBeVisible()
  await expect(actions.getByRole('button', { name: 'Save project' })).toBeVisible()
  await expect(actions.locator('span')).toHaveCount(0)
})
