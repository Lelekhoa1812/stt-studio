import { expect, test, type Page } from '@playwright/test'
import { mockHealthAndModels } from './helpers'

type Job = Record<string, any>

function job(id: string, filename: string, extra: Job = {}): Job {
  return { id, filename, status: 'completed', created_at: 1_795_000_000, model: 'small', language: null, batch_id: null, info: { language: 'en' }, tags: [], folder: null, has_audio: false,
    segments: [{ start: 0, end: 2, text: 'hello there friend' }], ...extra }
}

async function mockApi(page: Page) {
  const state = { jobs: [job('a', 'alpha.wav', { folder: 'Clients/Acme' }), job('b', 'beta.wav')], lists: [] as string[] }
  const within = (folder: string | null, parent: string) => folder === parent || Boolean(folder?.startsWith(`${parent}/`))
  await mockHealthAndModels(page)
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: state.jobs.length, batches: 0, bytes: 2048 } }))
  await page.route('**/api/folders', route => {
    const counts = new Map<string, number>()
    state.jobs.forEach(item => item.folder?.split('/').forEach((_: string, i: number, parts: string[]) => {
      const name = parts.slice(0, i + 1).join('/'); counts.set(name, (counts.get(name) ?? 0) + 1)
    }))
    return route.fulfill({ json: { folders: [...counts].map(([folder, count]) => ({ folder, count })) } })
  })
  await page.route(/\/api\/jobs\?/, route => {
    const params = new URL(route.request().url()).searchParams, folder = params.get('folder')
    state.lists.push(params.toString())
    const found = state.jobs.filter(item => !folder || within(item.folder, folder))
    return route.fulfill({ json: { jobs: found.map(({ segments, ...summary }) => summary), total: found.length } })
  })
  await page.route(/\/api\/jobs\/[^/?]+$/, route => route.fulfill({ json: state.jobs.find(item => route.request().url().endsWith(`/${item.id}`)) }))
  await page.route('**/api/jobs/folder', route => {
    const { ids, folder } = route.request().postDataJSON()
    state.jobs.forEach(item => { if (ids.includes(item.id)) item.folder = folder })
    return route.fulfill({ json: { folder, moved: ids, skipped: [] } })
  })
  await page.route('**/api/folders/rename', route => {
    const { folder, to } = route.request().postDataJSON()
    state.jobs.forEach(item => { if (within(item.folder, folder)) item.folder = to + item.folder.slice(folder.length) })
    return route.fulfill({ json: { folder: to, moved: 1 } })
  })
  return state
}

async function openHistory(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.locator('.history-item').first()).toBeVisible()
}

test('files, filters and renames folders', async ({ page }) => {
  const state = await mockApi(page)
  await openHistory(page)
  await expect(page.locator('.history-item').first().locator('.history-folder')).toHaveText('Clients/Acme')
  await page.getByRole('combobox', { name: 'Filter by folder' }).selectOption('Clients')
  await expect(page.locator('.history-item')).toHaveCount(1)
  expect(state.lists.at(-1)).toContain('folder=Clients')
  await page.getByRole('button', { name: 'Rename folder' }).click()
  const rename = page.getByRole('dialog', { name: 'Rename “Clients”' })
  await rename.getByLabel('New name').fill('Customers')
  await rename.getByRole('button', { name: 'Rename' }).click()
  await expect(page.locator('.history-folder')).toHaveText('Customers/Acme')
  await page.getByRole('combobox', { name: 'Filter by folder' }).selectOption('')
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  await page.getByRole('checkbox', { name: 'Select beta.wav' }).check()
  await page.getByRole('button', { name: 'Move to folder' }).click()
  const move = page.getByRole('dialog', { name: 'Move the selected transcripts' })
  await move.getByRole('textbox').or(move.getByRole('combobox')).fill('Team')
  await move.getByRole('button', { name: 'Move 1' }).click()
  await expect(page.getByText('Moved to Team: 1 transcript.')).toBeVisible()
  await expect(page.locator('.history-item').nth(1).locator('.history-folder')).toHaveText('Team')
})

test('moves the open transcript, and the list follows', async ({ page }) => {
  await mockApi(page)
  await openHistory(page)
  await page.locator('.history-open').filter({ hasText: 'beta.wav' }).click()
  const box = page.getByLabel('Folder', { exact: true })
  await box.fill('Inbox')
  await box.press('Enter')
  await expect(page.locator('.history-item').nth(1).locator('.history-folder')).toHaveText('Inbox')
})

test('imports a text file, which has no times and no subtitle export', async ({ page }) => {
  const state = await mockApi(page)
  await page.route('**/api/import', route => {
    const made = job('c', 'notes.txt', { model: 'imported', info: { imported: 'txt', timed: false }, segments: [{ start: 0, end: 0, text: '<b>first</b>' }, { start: 0, end: 0, text: 'second' }] })
    state.jobs.unshift(made)
    return route.fulfill({ status: 201, json: made })
  })
  await openHistory(page)
  await page.getByLabel('Transcript files to import').setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('<b>first</b>\nsecond') })
  await expect(page.getByText('Imported from a file, so there is no audio.')).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at line 1' })).toHaveValue('<b>first</b>')
  await expect(page.locator('.segment-row .timestamp').first()).toHaveText('1')
  await page.getByRole('button', { name: 'Export' }).click()
  await expect(page.getByRole('menuitem', { name: /Plain text/ })).toBeVisible()
  await expect(page.getByRole('menuitem', { name: /SubRip|WebVTT/ })).toHaveCount(0)
})

test('says why a file was not imported, and fits 320 px', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 700 })
  await mockApi(page)
  await page.route('**/api/import', route => route.fulfill({ status: 422, json: { detail: 'No captions with timestamps were found in this file' } }))
  await openHistory(page)
  await page.getByLabel('Transcript files to import').setInputFiles({ name: 'bad.srt', mimeType: 'text/plain', buffer: Buffer.from('x') })
  await expect(page.getByRole('alert')).toContainText('bad.srt: No captions')
  await page.locator('.history-open').filter({ hasText: 'alpha.wav' }).click()
  await expect(page.getByLabel('Folder', { exact: true })).toHaveValue('Clients/Acme')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})
