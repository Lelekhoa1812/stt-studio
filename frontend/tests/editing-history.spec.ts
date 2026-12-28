import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { chooseSyntheticAudio, defaultCapabilities, mockHealthAndModels, syntheticWav } from './helpers'

type Row = { start: number; end: number; text: string; speaker?: string }
type Put = { segments: Row[]; base_edited_at?: number | null }

const original: Row[] = [
  { start: 0, end: 4, text: 'good morning everyone' },
  { start: 4, end: 6, text: 'send the budget' },
  { start: 6, end: 9, text: 'by friday please' },
]

// A small stand-in for the engine: one saved job whose transcript can be edited, restored and searched.
async function mockEngine(page: Page, extra: Record<string, unknown> = {}) {
  const job: Record<string, any> = { id: 'job-1', status: 'completed', model: 'small', runtime: 'faster-whisper', compute_type: 'int8', task: 'transcribe', filename: 'planning.wav', created_at: 1_790_000_000,
    info: { language: 'en', duration: 9 }, error: null, progress: 100, ai_results: [], speaker_names: {}, edited_at: null, has_audio: false, segments: original, ...extra }
  const seen = { puts: [] as Put[], searches: [] as (string | null)[], posts: [] as string[], conflict: false }
  await mockHealthAndModels(page)
  await page.route('**/api/storage', route => route.fulfill({ json: { data_dir: 'data', jobs: 1, batches: 0, bytes: 2048, audio_files: job.has_audio ? 1 : 0, audio_bytes: job.has_audio ? 4096 : 0 } }))
  await page.route(/\/api\/jobs\?/, route => {
    const q = new URL(route.request().url()).searchParams.get('q')
    seen.searches.push(q)
    const { segments, ...listed } = job
    const hit = q ? segments.find((row: Row) => row.text.includes(q)) : null
    const jobs = q && !hit ? [] : [{ ...listed, match: hit ? { start: hit.start, text: hit.text } : null }]
    return route.fulfill({ json: { jobs, total: jobs.length } })
  })
  await page.route('**/api/jobs', route => { seen.posts.push(route.request().postData() ?? ''); return route.fulfill({ status: 202, json: job }) })
  await page.route(/\/api\/jobs\/job-1$/, route => route.fulfill({ json: job }))
  await page.route('**/api/jobs/job-1/segments', route => {
    const body = route.request().postDataJSON() as Put
    seen.puts.push(body)
    if (seen.conflict && body.base_edited_at !== undefined) return route.fulfill({ status: 409, json: { detail: 'Changed in another window' } })
    job.segments = body.segments; job.edited_at = seen.puts.length
    return route.fulfill({ json: { edited_at: job.edited_at, segments: body.segments.length } })
  })
  await page.route('**/api/jobs/job-1/restore', route => { job.segments = original; job.edited_at = null; return route.fulfill({ json: job }) })
  await page.route('**/api/jobs/job-1/audio', route => {
    if (route.request().method() === 'DELETE') { job.has_audio = false; return route.fulfill({ json: { id: 'job-1', deleted: true } }) }
    return route.fulfill({ contentType: 'audio/wav', body: syntheticWav() })
  })
  return { job, seen }
}

const line = (page: Page, time: string) => page.getByRole('textbox', { name: `Transcript segment at ${time}` })
const texts = (page: Page) => page.locator('.segment-row textarea').evaluateAll(all => all.map(el => (el as HTMLTextAreaElement).value))

async function openSaved(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await page.locator('.history-open').first().click()
  await expect(line(page, '00:00:00')).toBeVisible()
}
async function transcribe(page: Page) {
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(line(page, '00:00:00')).toBeVisible()
}

test('an edit in History is saved, survives a reload, and can be restored to the original', async ({ page }) => {
  const { seen } = await mockEngine(page)
  await openSaved(page)
  await line(page, '00:00:00').fill('good evening everyone')
  await expect(page.getByText('Edits saved to History on this Mac')).toBeVisible()
  expect(seen.puts).toHaveLength(1)
  expect(seen.puts[0].base_edited_at).toBeNull()
  expect(seen.puts[0].segments[0]).toEqual({ start: 0, end: 4, text: 'good evening everyone' })

  await openSaved(page)
  await expect(line(page, '00:00:00')).toHaveValue('good evening everyone')
  await expect(page.locator('.history-item')).toContainText('Edited')
  await page.getByRole('button', { name: 'Restore the original' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Restore the original' }).click()
  await expect(line(page, '00:00:00')).toHaveValue('good morning everyone')
  await expect(page.getByRole('button', { name: 'Restore the original' })).toHaveCount(0)
})

test('an edit still waiting to be saved is sent before another view opens', async ({ page }) => {
  const { seen } = await mockEngine(page)
  await openSaved(page)
  await line(page, '00:00:04').fill('send the invoice')
  await page.getByRole('button', { name: 'Workspace', exact: true }).click()
  await expect.poll(() => seen.puts.at(-1)?.segments[1].text).toBe('send the invoice')
})

test('a transcript changed in another window is not overwritten without asking', async ({ page }) => {
  const { job, seen } = await mockEngine(page)
  await openSaved(page)
  seen.conflict = true
  job.segments = [{ ...original[0], text: 'the other window' }, ...original.slice(1)]; job.edited_at = 50
  await line(page, '00:00:00').fill('mine')
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('changed in another window')
  expect(job.segments[0].text).toBe('the other window')
  await alert.getByRole('button', { name: /mine|my/i }).click()
  await expect.poll(() => job.segments[0].text).toBe('mine')
  await expect(alert).toHaveCount(0)
})

test('History edits the engine refused are offered for recovery', async ({ page }) => {
  await mockEngine(page)
  await page.route('**/api/jobs/job-1/segments', route => route.fulfill({ status: 500, json: { detail: 'disk full' } }))
  await openSaved(page)
  await line(page, '00:00:00').fill('do not lose this')
  await expect(page.getByText('Unsaved edits · Session only until you save')).toBeVisible()
  await page.getByRole('button', { name: 'Workspace', exact: true }).click()
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(line(page, '00:00:00')).toHaveValue('do not lose this')
})

test('splits at the cursor, merges, undoes and redoes', async ({ page }) => {
  await mockEngine(page)
  await transcribe(page)
  const first = line(page, '00:00:00')
  await first.click()
  await first.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(5, 5))
  await page.getByRole('button', { name: 'Split line at the cursor' }).first().click()
  expect(await texts(page)).toEqual(['good', 'morning everyone', 'send the budget', 'by friday please'])
  await expect(page.locator('.segment-row textarea').first()).toBeFocused() // the mouse click must not take the cursor out of the line
  await page.getByRole('button', { name: 'Undo edit' }).click()
  expect(await texts(page)).toEqual(original.map(row => row.text))
  await page.getByRole('button', { name: 'Redo edit' }).click()
  await expect(page.locator('.segment-row')).toHaveCount(4)
  await page.getByRole('button', { name: 'Merge with the next line' }).nth(1).click()
  expect(await texts(page)).toEqual(['good', 'morning everyone send the budget', 'by friday please'])
  await expect(page.getByRole('button', { name: 'Merge with the next line' }).last()).toBeDisabled()
  await line(page, '00:00:06').press('ControlOrMeta+z')
  await expect(page.locator('.segment-row')).toHaveCount(4)
})

test('keeps the focus in the line when merging from the keyboard leaves nothing to merge', async ({ page }) => {
  await mockEngine(page)
  await transcribe(page)
  const merge = page.getByRole('button', { name: 'Merge with the next line' }).first()
  await merge.press('Enter')
  await expect(page.locator('.segment-row')).toHaveCount(2)
  await expect(merge).toBeFocused()
  await merge.press('Enter')
  await expect(page.locator('.segment-row')).toHaveCount(1)
  await expect(page.locator('.segment-row textarea')).toBeFocused()
})

test('searches saved transcripts by content and shows the matching line', async ({ page }) => {
  const { seen } = await mockEngine(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.locator('.history-item')).toHaveCount(1)
  const box = page.getByRole('textbox', { name: 'Search saved transcripts' })
  await box.fill('budget')
  await expect(page.locator('.history-match')).toHaveText('00:00:04 send the budget')
  await box.fill('zebra')
  await expect(page.getByText('No matches for “zebra”')).toBeVisible()
  await box.press('Escape')
  await expect(page.locator('.history-item')).toHaveCount(1)
  expect(seen.searches.filter(Boolean)).toEqual(['budget', 'zebra'])
})

test('reopening a transcript reconnects to an AI mode that is still running', async ({ page }) => {
  const { job } = await mockEngine(page, { ai_running: ['summary'] })
  await page.route('**/api/capabilities', route => route.fulfill({ json: { ...defaultCapabilities, ai: { available: true, model: 'nvidia/test', modes: ['summary', 'action_items'], reason: null } } }))
  let polls = 0
  await page.route(/\/api\/jobs\/job-1$/, route => {
    polls += 1
    if (polls > 2) {
      job.ai_running = []
      job.ai_results = [{ mode: 'summary', model: 'nvidia/test', text: 'The budget is due on Friday.', created_at: 1_790_000_100 }]
    }
    return route.fulfill({ json: job })
  })
  await openSaved(page)
  await expect(page.getByText('Generating summary. This can take a few minutes.')).toBeVisible()
  await expect(page.getByText('The budget is due on Friday.')).toBeVisible()
})

test('opens a saved AI result in History without sending the transcript again', async ({ page }) => {
  await mockEngine(page, { ai_results: [{ mode: 'summary', model: 'nvidia/test', text: 'The budget is due on Friday.', created_at: 1_790_000_100 }] })
  await openSaved(page)
  await expect(page.getByRole('radio', { name: 'Action items', exact: true })).toBeDisabled()  // no key in this mock
  await page.getByRole('radio', { name: 'Summary', exact: true }).click()
  await expect(page.getByText('The budget is due on Friday.')).toBeVisible()
})

test('plays kept audio in History and deletes it on request', async ({ page }) => {
  await mockEngine(page, { has_audio: true })
  await openSaved(page)
  await expect(page.locator('.history-item')).toContainText('Audio kept')
  await expect(page.getByRole('button', { name: '00:00:04' })).toBeEnabled()
  await page.getByRole('combobox', { name: /speed/i }).selectOption('1.5')
  expect(await page.locator('.saved-audio audio').evaluate((el: HTMLAudioElement) => el.playbackRate)).toBe(1.5)
  await page.getByRole('button', { name: 'Delete the kept audio' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete audio' }).click()
  await expect(page.getByText('The audio was not kept')).toBeVisible()
  await expect(page.locator('.history-item')).not.toContainText('Audio kept')
  await expect(page.getByRole('button', { name: '00:00:04' })).toBeDisabled()
  await expect(page.locator('#transcript-heading')).toBeFocused()
})

test('deleting kept audio updates the space used even when a search hides the transcript', async ({ page }) => {
  await mockEngine(page, { has_audio: true })
  await openSaved(page)
  await expect(page.getByLabel('Storage summary')).toContainText('kept audio')
  await page.getByLabel('Search saved transcripts').fill('nothing matches this')
  await expect(page.locator('.history-item')).toHaveCount(0)
  await page.getByRole('button', { name: 'Delete the kept audio' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete audio' }).click()
  await expect(page.getByLabel('Storage summary')).not.toContainText('kept audio')
})

test('reconnects to a running transcription after a reload', async ({ page }) => {
  const { job } = await mockEngine(page, { status: 'running', progress: 40, segments: [original[0]] })
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.locator('.progress-card')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Reconnected to the transcription that was running.')).toBeVisible()
  await expect(page.locator('.progress-card')).toContainText('planning.wav')
  Object.assign(job, { status: 'completed', segments: original })
  await expect(page.locator('.segment-row')).toHaveCount(3)
  await page.reload()
  await expect(page.getByText('Your transcript will appear here')).toBeVisible()
})

test('sends translate and keep audio only when they are chosen, and offers every language', async ({ page }) => {
  const { seen } = await mockEngine(page)
  await page.route('**/api/capabilities', route => route.fulfill({ json: { ...defaultCapabilities, languages: ['en', 'vi', 'yue', 'sw', 'mi'] } }))
  await page.goto('/')
  await expect(page.getByLabel('Language').locator('option[value="mi"]')).toHaveCount(1)
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(line(page, '00:00:00')).toBeVisible()
  expect(seen.posts[0]).not.toMatch(/name="(task|keep_audio)"/)
  await page.getByRole('checkbox', { name: /Translate to English/ }).check()
  await page.getByRole('checkbox', { name: /Keep the audio/ }).check()
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await page.getByRole('dialog').getByRole('button', { name: /replace|transcribe|run/i }).last().click()
  await expect.poll(() => seen.posts.length).toBe(2)
  expect(seen.posts[1]).toMatch(/name="task"\s+translate/)
  expect(seen.posts[1]).toMatch(/name="keep_audio"\s+true/)
})

test('exports Word through the local engine with speaker names applied', async ({ page }) => {
  await mockEngine(page, { segments: [{ ...original[0], speaker: 'Speaker 1' }], speaker_names: { 'Speaker 1': 'Priya' } })
  let sent: any
  await page.route('**/api/render', route => { sent = route.request().postDataJSON(); return route.fulfill({ contentType: 'application/octet-stream', body: 'PK-test' }) })
  await openSaved(page)
  await page.getByRole('button', { name: 'Export' }).click()
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: /Word document/ }).click()])
  expect(file.suggestedFilename()).toBe('planning.docx')
  expect(await readFile((await file.path())!, 'utf8')).toBe('PK-test')
  expect(sent).toMatchObject({ format: 'docx', title: 'planning', segments: [{ speaker: 'Priya', text: 'good morning everyone' }] })
})

test('on a phone, Workspace and History stay reachable and nothing scrolls sideways', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await mockEngine(page)
  await openSaved(page)
  await expect(page.getByRole('button', { name: 'Workspace', exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
})

test('an edit refused after another view opened is offered for recovery, and History brings it back', async ({ page }) => {
  const { seen } = await mockEngine(page)
  await openSaved(page)
  seen.conflict = true
  await line(page, '00:00:00').fill('typed just before leaving')
  await page.getByRole('button', { name: 'Workspace', exact: true }).click()  // inside the save delay
  await expect(page.getByText('Recovered unsaved edits')).toBeVisible()
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await page.locator('.history-open').first().click()
  await expect(line(page, '00:00:00')).toHaveValue('typed just before leaving')
})

test('unsaved History edits survive a reload', async ({ page }) => {
  await mockEngine(page)
  await page.route('**/api/jobs/job-1/segments', route => route.abort())
  await openSaved(page)
  await line(page, '00:00:00').fill('engine was down')
  await page.reload()  // at once, before the usual draft delay
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(line(page, '00:00:00')).toHaveValue('engine was down')
})

test('undoing while a save is running also reaches the engine', async ({ page }) => {
  const { job } = await mockEngine(page)
  await openSaved(page)
  let release = () => {}
  const held = new Promise<void>(resolve => { release = resolve })
  let first = true
  await page.route('**/api/jobs/job-1/segments', async route => { if (first) { first = false; await held } await route.fallback() })
  const sent = page.waitForRequest('**/api/jobs/job-1/segments')
  await line(page, '00:00:00').fill('a mistake')
  await sent
  await page.getByRole('button', { name: 'Undo edit' }).click()
  release()
  await expect.poll(() => job.segments[0].text).toBe('good morning everyone')
  await expect(page.getByText('Edits saved to History on this Mac')).toBeVisible()
})

test('restoring a draft keeps the speaker names that were saved', async ({ page }) => {
  const rows = [{ ...original[0], speaker: 'Speaker 1' }, { ...original[1], speaker: 'Speaker 2' }]
  await mockEngine(page, { segments: rows, speaker_names: { 'Speaker 1': 'Priya', 'Speaker 2': 'Tom' } })
  let names: unknown
  await page.route('**/api/jobs/job-1/segments', route => route.abort())
  await page.route('**/api/jobs/job-1/speaker-names', route => { names = route.request().postDataJSON(); return route.fulfill({ json: { speaker_names: { 'Speaker 1': 'Priyanka', 'Speaker 2': 'Tom' } } }) })
  await openSaved(page)
  await line(page, '00:00:00').fill('changed')
  await page.reload()
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await page.getByLabel('Name for Speaker 1').fill('Priyanka')
  await expect.poll(() => names).toEqual({ names: { 'Speaker 1': 'Priyanka' } })
  await expect(page.getByLabel('Name for Speaker 2')).toHaveValue('Tom')
})

test('a speaker name that failed to save is kept and sent again', async ({ page }) => {
  await mockEngine(page, { segments: [{ ...original[0], speaker: 'Speaker 1' }] })
  let down = true
  const sent: unknown[] = []
  await page.route('**/api/jobs/job-1/speaker-names', route => { sent.push(route.request().postDataJSON()); return down ? route.abort() : route.fulfill({ json: { speaker_names: { 'Speaker 1': 'Priya' } } }) })
  await openSaved(page)
  await page.getByLabel('Name for Speaker 1').fill('Priya')
  await expect(page.getByText('Names are not saved to History yet')).toBeVisible()
  down = false
  await page.getByRole('button', { name: 'Workspace', exact: true }).click()
  await expect.poll(() => sent.length).toBeGreaterThan(1)
  expect(sent.at(-1)).toEqual({ names: { 'Speaker 1': 'Priya' } })
})

test('a speaker name changed back during its save is sent again', async ({ page }) => {
  await mockEngine(page, { segments: [{ ...original[0], speaker: 'Speaker 1' }], speaker_names: { 'Speaker 1': 'Priya' } })
  const sent: any[] = []
  let release = () => {}
  const held = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/jobs/job-1/speaker-names', async route => { sent.push(route.request().postDataJSON().names); if (sent.length === 1) await held; await route.fulfill({ json: { speaker_names: sent.at(-1) } }) })
  await openSaved(page)
  await page.getByLabel('Name for Speaker 1').fill('Wrong')
  await expect.poll(() => sent.length).toBe(1)
  await page.getByLabel('Name for Speaker 1').fill('Priya')
  release()
  await expect.poll(() => sent.at(-1)).toEqual({ 'Speaker 1': 'Priya' })
})

test('names saved in another window appear here and are not overwritten', async ({ page }) => {
  const rows = [{ ...original[0], speaker: 'Speaker 1' }, { ...original[1], speaker: 'Speaker 2' }]
  await mockEngine(page, { segments: rows })
  const held: Record<string, string> = {}
  await page.route('**/api/jobs/job-1/speaker-names', route => {
    expect(route.request().method()).toBe('PATCH')
    Object.assign(held, route.request().postDataJSON().names)
    return route.fulfill({ json: { speaker_names: { ...held } } })
  })
  await openSaved(page)
  held['Speaker 2'] = 'Tom'  // saved by another window after this one opened the transcript
  await page.getByLabel('Name for Speaker 1').fill('Priya ')
  await expect(page.getByLabel('Name for Speaker 2')).toHaveValue('Tom')
  await expect(page.getByLabel('Name for Speaker 1')).toHaveValue('Priya ')  // still being typed
  expect(held).toEqual({ 'Speaker 1': 'Priya ', 'Speaker 2': 'Tom' })
})

test('a search forgets its matches when the original is restored', async ({ page }) => {
  await mockEngine(page, { segments: [original[0], { ...original[1], text: 'send the zebra' }, original[2]], edited_at: 5 })
  await openSaved(page)
  await page.getByRole('textbox', { name: 'Search transcript' }).fill('zebra')
  await expect.poll(() => texts(page)).toEqual(['send the zebra'])
  await page.getByRole('button', { name: 'Restore the original' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Restore the original' }).click()
  await expect(page.getByRole('button', { name: 'Restore the original' })).toHaveCount(0)
  await expect.poll(() => texts(page)).toEqual([])
})

test('a search forgets its matches when the other version is loaded', async ({ page }) => {
  const { job, seen } = await mockEngine(page)
  await openSaved(page)
  await page.getByRole('textbox', { name: 'Search transcript' }).fill('budget')
  await expect.poll(() => texts(page)).toEqual(['send the budget'])
  seen.conflict = true
  job.segments = [original[0], { ...original[1], text: 'send the invoice' }, original[2]]; job.edited_at = 50
  await line(page, '00:00:04').fill('send my budget')
  await page.getByRole('button', { name: 'Load the other version' }).click()
  await expect.poll(() => texts(page)).toEqual([])
})
