import { expect, test, type Page } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels, syntheticWav } from './helpers'

type Job = Record<string, any>
type State = { jobs: Job[]; posts: Record<string, any[]>; retention: number | null }

function job(id: string, filename: string, extra: Job = {}): Job {
  return { id, filename, status: 'completed', created_at: 1_795_000_000, model: 'small', language: null, batch_id: null, info: { language: 'en' }, tags: [], has_audio: false,
    segments: [{ start: 0, end: 2, text: 'hello there friend', unsure: ['there', 'gone'] }, { start: 2, end: 4, text: 'second line' }], ...extra }
}

async function mockApi(page: Page, jobs: Job[] = [job('a', 'alpha.wav', { tags: ['Clients'], has_audio: true }), job('b', 'beta.wav')]) {
  const state: State = { jobs, posts: {}, retention: null }
  const record = (name: string, value: unknown) => (state.posts[name] ??= []).push(value)
  const find = (url: string) => state.jobs.find(item => item.id === new URL(url).pathname.split('/')[3])
  await mockHealthAndModels(page)
  await page.route('**/api/storage', route => route.fulfill({ json: { jobs: state.jobs.length, batches: 0, bytes: 2048 } }))
  await page.route('**/api/tags', route => {
    const counts = new Map<string, number>()
    state.jobs.forEach(item => item.tags.forEach((tag: string) => counts.set(tag, (counts.get(tag) ?? 0) + 1)))
    return route.fulfill({ json: { tags: [...counts].map(([tag, count]) => ({ tag, count })) } })
  })
  await page.route(/\/api\/jobs\?/, route => {
    const params = new URL(route.request().url()).searchParams, tag = params.get('tag')
    record('list', params.toString())
    const found = state.jobs.filter(item => !tag || item.tags.includes(tag))
    return route.fulfill({ json: { jobs: found.map(({ segments, ...summary }) => summary), total: found.length } })
  })
  await page.route(/\/api\/jobs\/[^/?]+$/, route => {
    const found = find(route.request().url())
    if (!found) return route.fulfill({ status: 404, json: { detail: 'Job not found' } })
    return route.fulfill({ json: found })
  })
  await page.route(/\/api\/jobs\/[^/]+\/audio$/, route => route.fulfill({ contentType: 'audio/wav', body: syntheticWav() }))
  await page.route(/\/api\/jobs\/[^/]+\/tags$/, route => {
    const found = find(route.request().url())!
    found.tags = route.request().postDataJSON().tags
    record('tags', found.tags)
    return route.fulfill({ json: { id: found.id, tags: found.tags } })
  })
  await page.route('**/api/settings*', route => {
    if (route.request().method() === 'PUT') {
      state.retention = route.request().postDataJSON().audio_retention_days
      record('settings', state.retention)
      return route.fulfill({ json: { audio_retention_days: state.retention, deleted_audio: state.retention ? 1 : 0 } })
    }
    const preview = new URL(route.request().url()).searchParams.get('preview_days')
    return route.fulfill({ json: { audio_retention_days: state.retention, ...(preview ? { would_delete: 1 } : {}) } })
  })
  return state
}

async function openHistory(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.locator('.history-item').first()).toBeVisible()
}
const openItem = (page: Page, name: string) => page.locator('.history-open').filter({ hasText: name }).click()

test('deletes several transcripts with one confirmation and says what was skipped', async ({ page }) => {
  const state = await mockApi(page, [job('a', 'alpha.wav'), job('b', 'beta.wav'), job('c', 'gamma.wav'), job('d', 'delta.wav', { status: 'running' })])
  await page.route('**/api/jobs/delete', route => {
    const { ids } = route.request().postDataJSON()
    state.posts.delete = ids
    state.jobs = state.jobs.filter(item => item.id !== 'a')
    return route.fulfill({ json: { deleted: ['a'], skipped: [{ id: 'b', reason: 'still running' }] } })
  })
  await openHistory(page)
  await openItem(page, 'alpha.wav')
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: 'Select delta.wav' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Delete selected' })).toBeDisabled()
  await page.getByRole('checkbox', { name: 'Select alpha.wav' }).check()
  await page.getByRole('checkbox', { name: 'Select beta.wav' }).check()
  await page.getByRole('button', { name: 'Delete selected' }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete the selected transcripts?' })
  await expect(dialog).toContainText('2 saved transcripts')
  expect(state.posts.delete).toBeUndefined()
  await dialog.getByRole('button', { name: 'Delete 2' }).click()
  await expect(page.getByText('Deleted 1 transcript from this Mac. Skipped 1: 1 still running.')).toBeVisible()
  expect(state.posts.delete).toEqual(['a', 'b'])
  await expect(page.locator('.history-item')).toHaveCount(3)
  await expect(page.getByRole('heading', { name: 'Choose a saved transcript' })).toBeVisible()
})

test('keeps the selection and shows the reason when a bulk delete fails', async ({ page }) => {
  await mockApi(page)
  await page.route('**/api/jobs/delete', route => route.fulfill({ status: 503, json: { detail: 'Storage is busy' } }))
  await openHistory(page)
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  await page.getByRole('button', { name: 'Select all shown' }).click()
  await page.getByRole('button', { name: 'Delete selected' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Delete 2' }).click()
  await expect(dialog.getByRole('alert')).toContainText('Storage is busy')
  await expect(page.locator('.history-item')).toHaveCount(2)
})

test('adds, filters by and removes tags', async ({ page }) => {
  const state = await mockApi(page)
  await openHistory(page)
  await expect(page.locator('.history-item').first().locator('.history-tags')).toContainText('Clients')
  await openItem(page, 'beta.wav')
  await page.getByRole('textbox', { name: 'Add a tag' }).fill('Urgent')
  await page.getByRole('textbox', { name: 'Add a tag' }).press('Enter')
  await expect(page.getByRole('button', { name: 'Remove tag Urgent' })).toBeVisible()
  await expect(page.locator('.history-item').nth(1).locator('.history-tags')).toContainText('Urgent')
  await page.getByRole('combobox', { name: 'Filter by tag' }).selectOption('Urgent')
  await expect(page.locator('.history-item')).toHaveCount(1)
  expect(state.posts.list.at(-1)).toContain('tag=Urgent')
  await page.getByRole('button', { name: 'Remove tag Urgent' }).click()
  await expect(page.locator('.history-item')).toHaveCount(2)
  expect(state.posts.tags).toEqual([['Urgent'], []])
  await expect(page.getByRole('textbox', { name: 'Add a tag' })).toBeFocused()
})

test('shows why a tag was refused', async ({ page }) => {
  await mockApi(page)
  await page.route(/\/api\/jobs\/[^/]+\/tags$/, route => route.fulfill({ status: 404, json: { detail: 'Job not found' } }))
  await openHistory(page)
  await openItem(page, 'beta.wav')
  await page.getByRole('textbox', { name: 'Add a tag' }).fill('Urgent')
  await page.getByRole('button', { name: 'Add tag' }).click()
  await expect(page.getByRole('group', { name: 'Tags' }).getByRole('alert')).toHaveText('Job not found')
  await expect(page.getByRole('textbox', { name: 'Add a tag' })).toHaveValue('Urgent')
})

test('confirms before setting a limit on kept recordings', async ({ page }) => {
  const state = await mockApi(page)
  await openHistory(page)
  await page.locator('summary').filter({ hasText: 'Recordings and backup' }).click()
  const limit = page.getByRole('combobox', { name: /Delete kept recordings after/ })
  await expect(limit).toHaveValue('never')
  await limit.selectOption('30')
  const dialog = page.getByRole('dialog', { name: 'Delete old recordings?' })
  await expect(dialog).toContainText('1 kept recording older than 30 days will be deleted now.')
  await expect(dialog).toContainText('Transcripts stay.')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(limit).toHaveValue('never')
  expect(state.posts.settings).toBeUndefined()
  await limit.selectOption('90')
  await page.getByRole('dialog').getByRole('button', { name: 'Set the limit' }).click()
  await expect(page.getByText('Saved. 1 recording deleted now. Transcripts stay.')).toBeVisible()
  await expect(limit).toHaveValue('90')
  await limit.selectOption('never')
  await expect(page.getByText('Kept recordings are no longer deleted automatically.')).toBeVisible()
  expect(state.posts.settings).toEqual([90, null])
})

test('downloads a backup with or without recordings and restores one', async ({ page }) => {
  const state = await mockApi(page)
  await page.route('**/api/restore', route => {
    expect(route.request().postData()).toContain('name="file"')
    state.jobs.push(job('r', 'restored.wav'))
    return route.fulfill({ json: { restored: 1, already_present: 2, recordings: 1 } })
  })
  await openHistory(page)
  await page.locator('summary').filter({ hasText: 'Recordings and backup' }).click()
  // The browser streams the backup from a plain link, so the page only chooses its address.
  const link = page.getByRole('link', { name: 'Download backup' })
  await expect(link).toHaveAttribute('href', '/api/backup')
  await expect(link).toHaveAttribute('download', '')
  await page.getByRole('checkbox', { name: 'Include kept recordings' }).check()
  await expect(link).toHaveAttribute('href', '/api/backup?include_audio=true')
  await page.getByLabel('Backup file to restore').setInputFiles({ name: 'backup.zip', mimeType: 'application/zip', buffer: Buffer.from('PK') })
  await expect(page.getByText('Restored 1 transcript and 1 recording. 2 already here.')).toBeVisible()
  await expect(page.locator('.history-item')).toHaveCount(3)
})

test('explains a refused restore', async ({ page }) => {
  await mockApi(page)
  await page.route('**/api/restore', route => route.fulfill({ status: 422, json: { detail: 'This is not an STT Studio backup' } }))
  await openHistory(page)
  await page.locator('summary').filter({ hasText: 'Recordings and backup' }).click()
  await page.getByLabel('Backup file to restore').setInputFiles({ name: 'other.zip', mimeType: 'application/zip', buffer: Buffer.from('PK') })
  await expect(page.locator('.history-tools').getByRole('alert')).toContainText('not an STT Studio backup')
})

test('a running History transcription shows how long it has been waiting', async ({ page }) => {
  await mockApi(page, [job('d', 'delta.wav', { status: 'running', progress: 40 })])
  await openHistory(page)
  await openItem(page, 'delta.wav')
  await expect(page.getByRole('button', { name: 'Cancel transcription' })).toBeVisible()
  await expect(page.getByText(/\d+s elapsed/)).toBeVisible()
})

test('transcribes a kept recording again, lists the new job and follows it to the end', async ({ page }) => {
  const state = await mockApi(page)
  await page.route('**/api/jobs/a/rerun', route => {
    state.posts.rerun = [route.request().postData()]
    state.jobs.unshift(job('new', 'alpha.wav', { status: 'queued', segments: [] }))
    return route.fulfill({ status: 202, json: { id: 'new', status: 'queued' } })
  })
  await openHistory(page)
  await openItem(page, 'beta.wav')
  await expect(page.getByRole('button', { name: 'Transcribe again' })).toHaveCount(0)
  await openItem(page, 'alpha.wav')
  await page.getByRole('button', { name: 'Transcribe again' }).click()
  const dialog = page.getByRole('dialog', { name: 'Transcribe again' })
  await expect(dialog.getByRole('combobox', { name: 'Model' })).toHaveValue('small')
  await dialog.getByRole('combobox', { name: 'Language' }).selectOption('vi')
  await dialog.getByRole('checkbox', { name: 'Translate to English' }).check()
  await dialog.getByRole('button', { name: 'Start transcription' }).click()
  await expect(page.locator('.history-item')).toHaveCount(3)
  await expect(page.getByRole('button', { name: 'Cancel transcription' })).toBeVisible()
  expect(state.posts.rerun[0]).toMatch(/name="language"\r\n\r\nvi/)
  expect(state.posts.rerun[0]).toMatch(/name="task"\r\n\r\ntranslate/)
  Object.assign(state.jobs[0], { status: 'completed', segments: [{ start: 0, end: 2, text: 'a new take' }] })
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('a new take')
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toBeEditable()
  await expect(page.getByText('The new transcription is ready in History.')).toBeVisible()
  await expect(page.locator('.history-item').first()).toContainText('Completed')
  await expect(page.getByRole('button', { name: 'Cancel transcription' })).toHaveCount(0)
})

for (const [status, detail] of [[404, 'No recording is kept for this job'], [422, 'This model does not support that language'], [429, 'At most 1 transcription job(s) may be active']] as const) {
  test(`shows the engine's ${status} message in the re-run dialog`, async ({ page }) => {
    await mockApi(page)
    await page.route('**/api/jobs/a/rerun', route => route.fulfill({ status, json: { detail } }))
    await openHistory(page)
    await openItem(page, 'alpha.wav')
    await page.getByRole('button', { name: 'Transcribe again' }).click()
    const dialog = page.getByRole('dialog', { name: 'Transcribe again' })
    await dialog.getByRole('button', { name: 'Start transcription' }).click()
    await expect(dialog.getByRole('alert')).toHaveText(detail)
    await expect(page.locator('.history-item')).toHaveCount(2)
  })
}

test('offers words to check, selects one, and keeps them through edits and saves', async ({ page }) => {
  await mockApi(page)
  const saved: any[] = []
  await page.route(/\/api\/jobs\/[^/]+\/segments$/, route => { saved.push(route.request().postDataJSON().segments); return route.fulfill({ json: { edited_at: saved.length } }) })
  await openHistory(page)
  await openItem(page, 'beta.wav')
  const words = page.getByRole('group', { name: 'Words to check at 00:00:00' })
  await expect(words.getByRole('button')).toHaveText(['there'])
  await expect(page.getByRole('group', { name: 'Words to check at 00:00:02' })).toHaveCount(0)
  await words.getByRole('button', { name: 'there' }).click()
  const line = page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })
  await expect(line).toBeFocused()
  expect(await line.evaluate((el: HTMLTextAreaElement) => el.value.slice(el.selectionStart, el.selectionEnd))).toBe('there')
  await page.getByRole('button', { name: 'Merge with the next line' }).first().click()
  await expect(words.getByRole('button')).toHaveText(['there'])
  await expect.poll(() => saved.at(-1)?.[0].unsure).toEqual(['there', 'gone'])
  await line.fill('hello their friend')
  await expect(words).toHaveCount(0)
  await line.fill('hello there, friend')
  await expect(words.getByRole('button')).toHaveText(['there'])
})

test('marks words to check only when asked, for single files and batches', async ({ page }) => {
  await mockHealthAndModels(page)
  const bodies: string[] = []
  await page.route(/\/api\/(jobs|batches)$/, route => {
    bodies.push(route.request().postData() ?? '')
    return route.fulfill({ status: 503, json: { detail: 'Not now' } })
  })
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect.poll(() => bodies.length).toBe(1)
  expect(bodies[0]).not.toContain('mark_unsure')
  await page.getByRole('checkbox', { name: 'Mark words to check' }).check()
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect.poll(() => bodies.length).toBe(2)
  expect(bodies[1]).toMatch(/name="mark_unsure"\r\n\r\ntrue/)
  await page.locator('input[type="file"][multiple]').setInputFiles({ name: 'one.wav', mimeType: 'audio/wav', buffer: syntheticWav() })
  await page.getByRole('button', { name: /Transcribe 1 file|Start batch/ }).click()
  await expect.poll(() => bodies.length).toBe(3)
  expect(bodies[2]).toMatch(/name="mark_unsure"\r\n\r\ntrue/)
})

test('lists the keyboard shortcuts and seeks with J, L and the arrow keys outside text fields', async ({ page }) => {
  await mockApi(page)
  // A longer silent file, so five seconds is a real step.
  const wav = syntheticWav(), samples = 8000 * 30 * 2
  const long = Buffer.concat([wav.subarray(0, 44), Buffer.alloc(samples)])
  long.writeUInt32LE(36 + samples, 4); long.writeUInt32LE(samples, 40)
  await page.route(/\/api\/jobs\/[^/]+\/audio$/, route => {
    // Seeking needs byte ranges, as the engine serves them.
    const [, from, to] = /bytes=(\d+)-(\d*)/.exec(route.request().headers().range ?? '') ?? []
    if (!from) return route.fulfill({ contentType: 'audio/wav', body: long, headers: { 'accept-ranges': 'bytes' } })
    const end = to ? Number(to) : long.length - 1
    return route.fulfill({ status: 206, contentType: 'audio/wav', body: long.subarray(Number(from), end + 1), headers: { 'accept-ranges': 'bytes', 'content-range': `bytes ${from}-${end}/${long.length}` } })
  })
  await openHistory(page)
  await page.getByRole('button', { name: 'Keyboard shortcuts' }).click()
  const dialog = page.getByRole('dialog', { name: 'Keyboard shortcuts' })
  await expect(dialog).toContainText('Go back 5 seconds')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await openItem(page, 'alpha.wav')
  const position = page.getByRole('slider', { name: 'Audio position' })
  await expect(position).toHaveAttribute('max', /^30/)
  await page.locator('.breadcrumb').click()
  // The seek is checked on the element, which is what a person hears.
  const at = () => page.locator('audio').first().evaluate(() => Math.round(Math.max(...[...document.querySelectorAll('audio')].map(a => a.currentTime))))
  for (const [key, seconds] of [['l', 5], ['ArrowRight', 10], ['j', 5], ['ArrowLeft', 0]] as const) {
    await page.keyboard.press(key)
    await expect.poll(at).toBe(seconds)
  }
  await page.getByRole('textbox', { name: 'Add a tag' }).fill('')
  await page.getByRole('textbox', { name: 'Add a tag' }).press('?')
  await page.getByRole('textbox', { name: 'Add a tag' }).press('l')
  await expect(dialog).toBeHidden()
  expect(await at()).toBe(0)
  await page.locator('.breadcrumb').click()
  await page.keyboard.press('?')
  await expect(dialog).toBeVisible()
})

test('fits 375px without sideways scrolling and keeps text at 12px or more', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await mockApi(page)
  await openHistory(page)
  await openItem(page, 'alpha.wav')
  await page.locator('summary').filter({ hasText: 'Recordings and backup' }).click()
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  const small = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>('.history-panel *, .saved-meta *, .unsure-words *')]
    .filter(el => el.getClientRects().length && [...el.childNodes].some(node => node.nodeType === 3 && node.textContent!.trim()) && parseFloat(getComputedStyle(el).fontSize) < 12)
    .map(el => el.textContent))
  expect(small).toEqual([])
})

test('moves the keyboard focus into the selection controls and back again', async ({ page }) => {
  await mockApi(page)
  await openHistory(page)
  await page.getByRole('button', { name: 'Select', exact: true }).press('Enter')
  await expect(page.getByRole('button', { name: 'Select all shown' })).toBeFocused()
  await page.getByRole('button', { name: 'Done' }).press('Enter')
  await expect(page.getByRole('button', { name: 'Select', exact: true })).toBeFocused()
})

test('says before transcribing again that the chosen model must be downloaded', async ({ page }) => {
  await mockApi(page)
  await openHistory(page)
  await openItem(page, 'alpha.wav')
  await page.getByRole('button', { name: 'Transcribe again' }).click()
  await expect(page.getByRole('dialog').getByText('First use downloads this model')).toBeVisible()
})

test('brings an opened transcript into view on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 700 })
  await mockApi(page, Array.from({ length: 8 }, (_, index) => job(`j${index}`, `talk-${index}.wav`)))
  await openHistory(page)
  await openItem(page, 'talk-0.wav')
  await expect.poll(() => page.locator('.transcript-panel').evaluate(panel => panel.getBoundingClientRect().top)).toBeLessThan(200)
})

test('tells vocabulary fixes apart from a person’s own edit in the list', async ({ page }) => {
  await mockApi(page, [job('a', 'alpha.wav', { edited_at: 10, info: { language: 'en', vocabulary_edited_at: 10 } }),
    job('b', 'beta.wav', { edited_at: 20, info: { language: 'en', vocabulary_edited_at: 10 } })])
  await openHistory(page)
  await expect(page.locator('.history-item').filter({ hasText: 'alpha.wav' })).toContainText('Fixes applied')
  await expect(page.locator('.history-item').filter({ hasText: 'beta.wav' })).toContainText('Edited')
})
