import { expect, test, type Page } from '@playwright/test'
import { mockHealthAndModels, syntheticWav } from './helpers'

const row = (id: string, extra: Record<string, unknown> = {}) => ({ id, filename: `${id}.wav`, status: 'completed', created_at: 1_795_000_000, model: 'small', language: null, batch_id: null, info: {}, tags: [], ...extra })

test('a running batch shows how long it has been waiting', async ({ page }) => {
  await mockHealthAndModels(page)
  const batch = { id: 'b1', total: 2, done: false, counts: { running: 1, queued: 1 }, jobs: [{ id: 'one', filename: 'one.wav', status: 'running', progress: 20, segments: [] }, { id: 'two', filename: 'two.wav', status: 'queued', segments: [] }] }
  await page.route('**/api/batches', route => route.fulfill({ status: 202, json: batch }))
  await page.route(/\/api\/batches\/b1/, route => route.fulfill({ json: batch }))
  await page.goto('/')
  await page.locator('input[type="file"][multiple]').setInputFiles(['one.wav', 'two.wav'].map(name => ({ name, mimeType: 'audio/wav', buffer: syntheticWav() })))
  await page.getByRole('button', { name: 'Start batch (2)' }).click()
  await expect(page.getByText('1 running')).toBeVisible()
  await expect(page.getByText(/\d+s elapsed/)).toBeVisible()
})

test('shows the text so far of the running batch file, reading only that file', async ({ page }) => {
  await mockHealthAndModels(page)
  const read: string[] = []
  const batch = { id: 'b1', total: 2, done: false, counts: { running: 1, queued: 1 }, jobs: [{ id: 'one', filename: 'one.wav', status: 'running', segments: [] }, { id: 'two', filename: 'two.wav', status: 'queued', segments: [] }] }
  await page.route('**/api/batches', route => route.fulfill({ status: 202, json: batch }))
  await page.route(/\/api\/batches\/b1/, route => route.fulfill({ json: batch }))
  await page.route(/\/api\/jobs\/[^/?]+$/, route => {
    read.push(new URL(route.request().url()).pathname)
    return route.fulfill({ json: { id: 'one', status: 'running', segments: [{ start: 0, end: 2, text: 'words so far' }] } })
  })
  await page.goto('/')
  await page.locator('input[type="file"][multiple]').setInputFiles(['one.wav', 'two.wav'].map(name => ({ name, mimeType: 'audio/wav', buffer: syntheticWav() })))
  await page.getByRole('button', { name: 'Start batch (2)' }).click()
  await page.waitForTimeout(1500)
  expect(read).toEqual([])  // nothing is read until the text is opened
  const toggle = page.getByRole('button', { name: 'Show text so far' })
  await toggle.click()
  await expect(page.locator('.batch-text')).toContainText('words so far')
  expect(new Set(read)).toEqual(new Set(['/api/jobs/one']))
  await page.getByRole('button', { name: 'Text so far · hide' }).click()
  await expect(page.locator('.batch-text')).toHaveCount(0)
})

async function history(page: Page, jobs: ReturnType<typeof row>[]) {
  const state = { jobs, deletes: [] as string[][], failOffset: -1 }
  await mockHealthAndModels(page)
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: state.jobs.length, batches: 0, bytes: 10 } }))
  await page.route(/\/api\/jobs\?/, route => {
    const params = new URL(route.request().url()).searchParams, limit = Number(params.get('limit')), offset = Number(params.get('offset'))
    if (offset === state.failOffset) return route.fulfill({ status: 503, json: { detail: 'Storage is busy' } })
    const found = state.jobs.filter(job => job.filename.includes(params.get('q') ?? ''))
    return route.fulfill({ json: { jobs: found.slice(offset, offset + limit), total: found.length } })
  })
  await page.route('**/api/jobs/delete', route => {
    const { ids } = route.request().postDataJSON()
    state.deletes.push(ids)
    state.jobs = state.jobs.filter(job => !ids.includes(job.id))
    return route.fulfill({ json: { deleted: ids, skipped: [] } })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.locator('.history-item').first()).toBeVisible()
  return state
}

test('a queued job in the list moves on without a reload', async ({ page }) => {
  const state = await history(page, [row('a', { status: 'queued' })])
  await expect(page.locator('.history-item')).toContainText('Queued')
  state.jobs = [row('a', { status: 'running' })]
  await expect(page.locator('.history-item')).toContainText('Running')
  state.jobs = [row('a')]
  await expect(page.locator('.history-item')).toContainText('Completed')
})

test('selects every matching transcript, past the ones shown, and deletes in batches of 500', async ({ page }) => {
  const state = await history(page, Array.from({ length: 620 }, (_, index) => row(`talk-${index}`)))
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  await page.getByRole('button', { name: 'Select all 620 saved' }).click()
  await expect(page.getByText('620 selected, 570 of them not shown')).toBeVisible()
  await page.getByRole('button', { name: 'Delete selected' }).click()
  await expect(page.getByRole('dialog')).toContainText('570 of them are not shown in the list.')
  await page.getByRole('dialog').getByRole('button', { name: 'Delete 620' }).click()
  await expect(page.getByText('Deleted 620 transcripts from this Mac.')).toBeVisible()
  expect(state.deletes.map(ids => ids.length)).toEqual([500, 120])
})

test('a new search drops the selection of every match, and a failed page selects nothing', async ({ page }) => {
  const state = await history(page, Array.from({ length: 260 }, (_, index) => row(`talk-${index}`)))
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  state.failOffset = 200
  await page.getByRole('button', { name: 'Select all 260 saved' }).click()
  await expect(page.getByRole('alert')).toContainText('Storage is busy')
  await expect(page.getByText('0 selected')).toBeVisible()
  state.failOffset = -1
  await page.getByRole('button', { name: 'Select all 260 saved' }).click()
  await expect(page.getByText('260 selected')).toBeVisible()
  await page.getByRole('textbox', { name: 'Search saved transcripts' }).fill('talk-1')
  await expect(page.getByText('0 selected')).toBeVisible()
})

test('transcribing again starts from the first job and sends only what the dialog shows', async ({ page }) => {
  const state = await history(page, [row('a', { model: 'medium', language: 'vi', task: 'translate', has_audio: true })])
  await page.route('**/api/jobs/a', route => route.fulfill({ json: { ...state.jobs[0], segments: [{ start: 0, end: 1, text: 'hi' }] } }))
  await page.route('**/api/jobs/a/audio', route => route.fulfill({ contentType: 'audio/wav', body: syntheticWav() }))
  let body = ''
  await page.route('**/api/jobs/a/rerun', route => { body = route.request().postData()!; return route.fulfill({ status: 503, json: { detail: 'Not now' } }) })
  await page.locator('.history-open').click()
  await page.getByRole('button', { name: 'Transcribe again' }).click()
  const dialog = page.getByRole('dialog', { name: 'Transcribe again' })
  await expect(dialog.getByRole('combobox', { name: 'Model' })).toHaveValue('medium')
  await expect(dialog.getByRole('combobox', { name: 'Language' })).toHaveValue('vi')
  await expect(dialog.getByRole('checkbox', { name: 'Translate to English' })).toBeChecked()
  await dialog.getByRole('combobox', { name: 'Language' }).selectOption('auto')
  await dialog.getByRole('button', { name: 'Start transcription' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Not now')
  expect([...body.matchAll(/name="(\w+)"/g)].map(match => match[1])).toEqual(['model', 'language', 'task'])
  expect(body).toMatch(/name="language"\r\n\r\nauto/)
})
