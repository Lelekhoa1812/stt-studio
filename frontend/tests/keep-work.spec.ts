import { expect, test, type Page } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels, syntheticWav } from './helpers'

// Work the person has done must never disappear without a warning or a way back.
type Row = { start: number; end: number; text: string; speaker?: string }
const rows: Row[] = [
  { start: 0, end: 4, text: 'good morning everyone', speaker: 'Speaker 1' },
  { start: 4, end: 6, text: 'send the budget', speaker: 'Speaker 2' },
]
const line = (page: Page, time = '00:00:00') => page.getByRole('textbox', { name: `Transcript segment at ${time}` })
const draftText = (page: Page) => page.evaluate(() => localStorage.getItem('sttStudio.draft') ?? '')

// One job. `other` is what another window saved; while `conflict` is set a save based on the old copy is refused.
async function engine(page: Page, extra: Record<string, unknown> = {}) {
  const job: Record<string, any> = { id: 'job-1', status: 'completed', filename: 'planning.wav', created_at: 1_790_000_000, info: { language: 'en', duration: 6 }, ai_results: [], speaker_names: {}, edited_at: null, has_audio: false, segments: rows, ...extra }
  const state = { conflict: false, refuse: 0, namesDown: false, posts: 0, active: 0 }
  await mockHealthAndModels(page)
  await page.route('**/api/health', route => route.fulfill({ json: { status: 'ok', active_jobs: state.active } }))
  await page.route('**/api/storage', route => route.fulfill({ json: { data_dir: 'data', jobs: 1, batches: 0, bytes: 1, audio_files: 0, audio_bytes: 0 } }))
  await page.route(/\/api\/jobs\?/, route => { const { segments: _s, ...listed } = job; return route.fulfill({ json: { jobs: [listed], total: 1 } }) })
  await page.route('**/api/jobs', route => { state.posts += 1; return state.refuse ? route.fulfill({ status: state.refuse, json: { detail: 'At most 1 transcription job(s) may be active' } }) : route.fulfill({ status: 202, json: job }) })
  await page.route(/\/api\/jobs\/job-1$/, route => route.fulfill({ json: route.request().method() === 'DELETE' ? { id: 'job-1', deleted: true } : job }))
  await page.route('**/api/jobs/job-1/cancel', route => { job.status = 'cancelled'; state.active = 0; return route.fulfill({ json: job }) })
  await page.route('**/api/jobs/job-1/segments', route => {
    const body = route.request().postDataJSON()
    if (state.conflict && body.base_edited_at !== undefined) return route.fulfill({ status: 409, json: { detail: 'Changed in another window' } })
    job.segments = body.segments; job.edited_at = (job.edited_at ?? 0) + 1
    return route.fulfill({ json: { edited_at: job.edited_at } })
  })
  await page.route('**/api/jobs/job-1/speaker-names', route => {
    if (state.namesDown) return route.fulfill({ status: 503, json: { detail: 'down' } })
    Object.assign(job.speaker_names, route.request().postDataJSON().names)
    return route.fulfill({ json: { id: 'job-1', speaker_names: job.speaker_names } })
  })
  return { job, state }
}
const history = (page: Page) => page.getByRole('button', { name: 'History', exact: true }).click()
const workspace = (page: Page) => page.getByRole('button', { name: 'Workspace', exact: true }).click()
const openJob = (page: Page) => page.locator('.history-open').first().click()
async function transcribe(page: Page) {
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(line(page)).toHaveValue('good morning everyone')
}
async function saveProject(page: Page) {
  await page.getByRole('button', { name: 'Save project' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Save project' }).click()
  await expect(page.getByText('Project saved in this browser')).toBeVisible()
}
async function openProject(page: Page) {
  await page.getByRole('button', { name: 'Open project' }).click()
  await page.locator('.project-open').first().click()
}
const seedDraft = (page: Page) => page.addInitScript(([baseline]) => {
  if (sessionStorage.getItem('seeded')) return
  sessionStorage.setItem('seeded', '1')
  localStorage.setItem('sttStudio.draft', JSON.stringify([{ jobId: 'job-1', baseline, segments: baseline.map((row, i) => i ? row : { ...row, text: 'recovered words' }), savedAt: 1, editedAt: null }]))
}, [rows.map((row, i) => ({ ...row, id: String(i) }))] as const)

test('reopening a transcript during a conflict keeps the edits and the choice', async ({ page }) => {
  const { job, state } = await engine(page)
  await page.goto('/'); await history(page); await openJob(page)
  state.conflict = true
  job.segments = [{ ...rows[0], text: 'from the other window' }, rows[1]]; job.edited_at = 9
  await line(page).fill('my own edit')
  await expect(page.getByText('changed in another window', { exact: false }).first()).toBeVisible()
  await openJob(page)
  await expect(line(page)).toHaveValue('my own edit')
  expect(await draftText(page)).toContain('my own edit')
  await page.getByRole('button', { name: 'Load the other version' }).click()
  await expect(line(page)).toHaveValue('from the other window')
  await expect.poll(() => draftText(page)).toBe('')
})

test('a conflict in the workspace follows the transcript into History', async ({ page }) => {
  const { job, state } = await engine(page)
  await transcribe(page)
  state.conflict = true
  job.segments = [{ ...rows[0], text: 'from the other window' }, rows[1]]; job.edited_at = 9
  await line(page).fill('workspace edit')
  await expect(page.getByRole('button', { name: 'Keep my edits' })).toBeVisible()
  await history(page); await openJob(page)
  await expect(line(page)).toHaveValue('workspace edit')
  await page.getByRole('button', { name: 'Keep my edits' }).click()
  await expect(page.getByText('Edits saved to History on this Mac')).toBeVisible()
  await workspace(page)
  await expect(line(page)).toHaveValue('workspace edit')
  await expect(page.getByRole('button', { name: 'Keep my edits' })).toHaveCount(0)
  expect(job.segments[0].text).toBe('workspace edit')
})

test('edits and names in an opened project survive a reload', async ({ page }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  await page.reload()
  await openProject(page)
  await line(page).fill('project edit')
  await page.getByRole('textbox', { name: /Speaker 1/ }).fill('Priya')
  await expect.poll(() => draftText(page)).toContain('Priya')
  await page.reload()
  await expect(page.getByText('Recovered unsaved edits')).toBeVisible()
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(line(page)).toHaveValue('project edit')
  await expect(page.getByRole('textbox', { name: /Speaker 1/ })).toHaveValue('Priya')
  await expect(page.getByText('Unsaved edits · saved copy unchanged')).toBeVisible()
  await page.getByRole('button', { name: 'Save changes' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Save changes' }).click()
  await expect.poll(() => draftText(page)).toBe('')
  await page.reload(); await openProject(page)
  await expect(line(page)).toHaveValue('project edit')
})

test('opening the project directly also brings its unsaved edits back', async ({ page }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  await page.reload(); await openProject(page)
  await line(page).fill('project edit')
  await expect.poll(() => draftText(page)).toContain('project edit')
  await page.reload(); await openProject(page)
  await expect(line(page)).toHaveValue('project edit')
  await expect(page.getByText('Recovered unsaved edits')).toHaveCount(0)
})

test('recovered edits cannot replace a running transcription', async ({ page }) => {
  await seedDraft(page)
  const { job } = await engine(page, { status: 'running', segments: [] })
  await page.goto('/')
  await expect(page.getByText('Recovered unsaved edits')).toBeVisible()
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('button', { name: 'Cancel transcription' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Restore', exact: true })).toBeDisabled()
  job.status = 'cancelled'
  await expect(page.getByRole('button', { name: 'Restore', exact: true })).toBeEnabled()
})

test('recovered edits come back without another file’s audio or name', async ({ page }) => {
  await seedDraft(page)
  await engine(page)
  await page.goto('/')
  await expect(page.getByText('Recovered unsaved edits')).toBeVisible()
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Discard and restore' }).click()
  await expect(line(page)).toHaveValue('recovered words')
  await expect(page.locator('.file-copy strong')).toHaveCount(0)
  await page.getByRole('button', { name: /^Export/ }).click()
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByText(/Plain text/).click()])
  expect(file.suggestedFilename()).toBe('planning.txt')
})

test('a line split before recovery can be edited on its own afterwards', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('sttStudio.draft', JSON.stringify([{ jobId: 'job-1', baseline: [{ id: '0', start: 0, end: 4, text: 'one two three four' }], segments: [{ id: '0', start: 0, end: 2, text: 'one two' }, { id: 'new-1', start: 2, end: 4, text: 'three four' }], savedAt: 1, editedAt: null }])))
  await engine(page, { segments: [{ start: 0, end: 4, text: 'one two three four' }] })
  await page.goto('/')
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await line(page).focus()
  await page.getByRole('button', { name: 'Split line at the cursor' }).first().click()
  await expect(page.locator('.segment-row')).toHaveCount(3)
  const ids = await page.locator('.segment-row').evaluateAll(all => all.map(el => el.getAttribute('data-segment-id')))
  expect(new Set(ids).size).toBe(3)
})

test('names typed while the engine is down are sent on the next visit', async ({ page }) => {
  const { job, state } = await engine(page)
  state.namesDown = true
  await page.goto('/'); await history(page); await openJob(page)
  await page.getByRole('textbox', { name: /Speaker 1/ }).fill('Priya')
  await expect(page.getByText(/tried again shortly/)).toBeVisible()
  state.namesDown = false
  await page.goto('about:blank'); await page.goto('/')
  await expect.poll(() => job.speaker_names['Speaker 1']).toBe('Priya')
  await expect.poll(() => page.evaluate(() => localStorage.getItem('sttStudio.speakerNames'))).toBeNull()
})

test('a line found by search stays while it is corrected', async ({ page }) => {
  const { job } = await engine(page)
  await page.goto('/'); await history(page); await openJob(page)
  await page.getByRole('textbox', { name: 'Search transcript' }).fill('morning')
  await expect(page.locator('.segment-row')).toHaveCount(1)
  await line(page).click()
  await line(page).evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(12, 12))
  await page.keyboard.press('Backspace')
  await page.keyboard.type(' tea')
  await expect(line(page)).toHaveValue('good mornin tea everyone')
  await expect(line(page)).toBeFocused()
  await expect.poll(() => job.segments[0].text).toBe('good mornin tea everyone')
  await page.getByRole('textbox', { name: 'Search transcript' }).fill('budget')
  await expect(line(page, '00:00:04')).toBeVisible()
  await expect(line(page)).toHaveCount(0)
})

test('deleting the open transcript in History marks the workspace copy as session only', async ({ page }) => {
  await engine(page)
  await transcribe(page)
  await history(page)
  await page.getByRole('button', { name: /^Delete/ }).first().click()
  await page.getByRole('dialog').getByRole('button', { name: /^Delete/ }).click()
  await expect(page.getByText('Saved transcript deleted from this Mac.')).toBeVisible()
  await workspace(page)
  await expect(line(page)).toHaveValue('good morning everyone')
  await expect(page.getByText('Session only · No longer in History')).toBeVisible()
})

test('a run the engine refuses leaves the transcript on screen', async ({ page }) => {
  const { state } = await engine(page)
  await transcribe(page)
  await line(page).fill('edited words')
  await expect(page.getByText('Edits saved to History on this Mac')).toBeVisible()
  state.refuse = 429
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await page.getByRole('dialog').getByRole('button', { name: /run again/ }).click()
  await expect(page.getByRole('alert')).toContainText('At most 1 transcription')
  await expect(line(page)).toHaveValue('edited words')
  await expect(line(page)).toBeEditable()
})

test('the next run is available as soon as a cancelled one ends', async ({ page }) => {
  const { state } = await engine(page, { status: 'running', segments: [] })
  await page.goto('/')
  await chooseSyntheticAudio(page)
  state.active = 1
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await page.getByRole('button', { name: 'Reconnect to local engine' }).click()  // the poll that sees the job running
  await page.getByRole('button', { name: 'Cancel transcription' }).click()
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeEnabled({ timeout: 5000 })
})

test('a project remembers Translate to English', async ({ page }) => {
  await engine(page)
  await page.goto('/')
  const translate = page.getByRole('switch', { name: /Translate/ }).or(page.getByRole('checkbox', { name: /Translate/ })).first()
  await translate.click()
  await chooseSyntheticAudio(page); await saveProject(page)
  await page.reload()
  await expect(translate).not.toBeChecked()
  await openProject(page)
  await expect(translate).toBeChecked()
})

test('a project file made from a very long file name opens again', async ({ page }) => {
  await engine(page)
  await page.goto('/')
  await page.locator('input[type="file"][accept^="audio"]:not([multiple])').setInputFiles({ name: `${'n'.repeat(215)}.wav`, mimeType: 'audio/wav', buffer: syntheticWav() })
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download project file' }).click()])
  const path = await file.path()
  await page.reload()
  const { readFile } = await import('node:fs/promises')
  await page.locator('input[aria-label="Project file to import"]').setInputFiles({ name: 'long.sttproj', mimeType: '', buffer: await readFile(path) })
  await expect(page.getByText(/^Imported/)).toBeVisible()
})

test('says when part of a recording could not be read', async ({ page }) => {
  await engine(page, { info: { language: 'en', duration: 6, audio_damaged: 'Part of this recording is damaged, so the transcript may have gaps.' } })
  await transcribe(page)
  await expect(page.getByText('Some of this recording could not be read.')).toBeVisible()
})

test('the narrowest phones do not scroll sideways', async ({ page }) => {
  await engine(page)
  await page.setViewportSize({ width: 320, height: 640 })
  await page.goto('/')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  await expect(page.getByRole('button', { name: 'Reconnect to local engine' })).toBeInViewport({ ratio: 1 })
})

const pickAudio = (page: Page, name: string) => page.locator('input[type="file"][accept^="audio"]:not([multiple])').setInputFiles({ name, mimeType: 'audio/wav', buffer: syntheticWav() })
const saveChanges = async (page: Page) => { await page.getByRole('button', { name: 'Save changes' }).click(); await page.getByRole('dialog').getByRole('button', { name: 'Save changes' }).click() }

test('recovered text from an unsaved import keeps its place when its audio is chosen again', async ({ page }) => {
  await page.addInitScript(([segments]) => { if (!sessionStorage.getItem('s')) { sessionStorage.setItem('s', '1'); localStorage.setItem('sttStudio.draft', JSON.stringify([{ jobId: 'project:import-1', baseline: segments, segments: segments.map((row, i) => i ? row : { ...row, text: 'recovered import' }), names: { 'Speaker 1': 'Priya' }, savedAt: 1 }])) } }, [rows.map((row, i) => ({ ...row, id: String(i) }))] as const)
  await engine(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(line(page)).toHaveValue('recovered import')
  await pickAudio(page, 'again.wav')
  await expect(page.locator('.file-copy strong')).toHaveText('again.wav')
  await expect(line(page)).toHaveValue('recovered import')
  await expect(page.getByRole('textbox', { name: /Speaker 1/ })).toHaveValue('Priya')
  await pickAudio(page, 'other.wav')  // a second choice is a replacement, so it asks
  await expect(page.getByRole('dialog')).toContainText('Replace the current workspace?')
  await page.keyboard.press('Escape')
  await saveProject(page)
  await expect.poll(() => draftText(page)).toBe('')
})

test('edits to an opened project survive deleting its History copy and reloading', async ({ page }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  await history(page)
  await page.getByRole('button', { name: /^Delete/ }).first().click()
  await page.getByRole('dialog').getByRole('button', { name: /^Delete/ }).click()
  await workspace(page)
  await line(page).fill('after the delete')
  await expect.poll(() => draftText(page)).toContain('after the delete')
  await page.reload(); await openProject(page)
  await expect(line(page)).toHaveValue('after the delete')
})

test('a deleted transcript is not kept in the browser until it is edited', async ({ page }) => {
  await engine(page)
  await transcribe(page)
  await history(page)
  await page.getByRole('button', { name: /^Delete/ }).first().click()
  await page.getByRole('dialog').getByRole('button', { name: /^Delete/ }).click()
  await workspace(page)
  await page.waitForTimeout(800)
  expect(await draftText(page)).toBe('')
  await line(page).fill('typed after the delete')
  await expect.poll(() => draftText(page)).toContain('typed after the delete')
})

test('edits continued in History during a conflict come back to the workspace', async ({ page }) => {
  const { job, state } = await engine(page)
  await transcribe(page)
  state.conflict = true
  await line(page).fill('first edit')
  await expect(page.getByRole('button', { name: 'Keep my edits' })).toBeVisible()
  await history(page); await openJob(page)
  await line(page).fill('first edit and more')
  await workspace(page)
  await expect(line(page)).toHaveValue('first edit and more')
  await expect(page.getByText('Recovered unsaved edits')).toHaveCount(0)
  await page.getByRole('button', { name: 'Keep my edits' }).click()
  await expect.poll(() => job.segments[0].text).toBe('first edit and more')
})

test('two windows saving one project are asked which version to keep', async ({ page, context }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  await page.reload(); await openProject(page)
  const other = await context.newPage()
  await engine(other)
  await other.goto('/'); await openProject(other)
  await line(page, '00:00:04').fill('edit in A')
  await line(other).fill('edit in B')
  await saveChanges(other)
  await expect(other.getByText('Project saved in this browser')).toBeVisible()
  await saveChanges(page)
  await expect(page.getByRole('dialog')).toContainText('saved in another window')
  await page.getByRole('button', { name: 'Save a copy' }).click()
  await expect(page.getByText('Project saved in this browser')).toBeVisible()
  await page.getByRole('button', { name: 'Open project' }).click()
  await expect(page.locator('.project-card')).toHaveCount(2)
})

test('a window that changed nothing leaves another window’s recovery copy alone', async ({ page, context }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  await page.reload(); await openProject(page)
  const other = await context.newPage()
  await engine(other)
  await other.goto('/'); await openProject(other)
  await line(page).fill('only in A')
  await expect.poll(() => draftText(page)).toContain('only in A')
  await pickAudio(other, 'else.wav')
  await expect(other.locator('.file-copy strong')).toHaveText('else.wav')
  expect(await draftText(other)).toContain('only in A')
})

test('edits recovered onto a newer save of the project still ask which version to keep', async ({ page, context }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  await page.reload(); await openProject(page)
  const other = await context.newPage()
  await engine(other)
  await other.goto('/'); await openProject(other)
  await line(page, '00:00:04').fill('edit in A')
  await expect.poll(() => draftText(page)).toContain('edit in A')
  await line(other).fill('edit in B')
  await saveChanges(other)
  await expect(other.getByText('Project saved in this browser')).toBeVisible()
  await page.reload(); await openProject(page)
  await expect(line(page, '00:00:04')).toHaveValue('edit in A')
  await saveChanges(page)
  await expect(page.getByRole('dialog')).toContainText('saved in another window')
})

test('edits from a window closed since are offered, not overwritten, in one already open', async ({ page, context }) => {
  await engine(page)
  await transcribe(page); await saveProject(page)
  const other = await context.newPage()
  await engine(other)
  await other.goto('/')
  await page.reload(); await openProject(page)
  await line(page).fill('typed in the closed window')
  await expect.poll(() => draftText(page)).toContain('typed in the closed window')
  await openProject(other)  // while the first window is still open its edits are its own
  await expect(line(other)).toHaveValue(rows[0].text)
  await line(other).fill('typed in the open window')
  await expect.poll(() => draftText(other)).toContain('typed in the open window')
  expect(await draftText(other)).toContain('typed in the closed window')
  await page.close()
  await other.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(other.getByRole('button', { name: 'Restore', exact: true })).toBeVisible()
})

test('text added in History during a conflict survives opening another transcript there', async ({ page }) => {
  const { job, state } = await engine(page)
  await page.route('**/api/jobs?*', route => route.fulfill({ json: { total: 2, jobs: [job, { ...job, id: 'job-2', filename: 'second.wav' }] } }))
  await page.route('**/api/jobs/job-2', route => route.fulfill({ json: { ...job, id: 'job-2', filename: 'second.wav', segments: [{ start: 0, end: 4, text: 'the second one' }] } }))
  await transcribe(page)
  state.conflict = true
  await line(page).fill('first edit')
  await expect(page.getByRole('button', { name: 'Keep my edits' })).toBeVisible()
  await history(page); await openJob(page)
  await line(page).fill('first edit and more')
  await page.getByRole('button', { name: /second\.wav/ }).first().click()
  await expect(line(page)).toHaveValue('the second one')
  await workspace(page)
  await expect(line(page)).toHaveValue('first edit and more')
  await page.getByRole('button', { name: 'Keep my edits' }).click()
  await expect.poll(() => job.segments[0].text).toBe('first edit and more')
  await expect.poll(() => draftText(page)).toBe('')
})

test('editing a transcript in History that was deleted in another window says so and keeps the text', async ({ page }) => {
  await engine(page)
  await page.goto('/'); await history(page); await openJob(page)
  await page.route('**/api/jobs/job-1**', route => route.fulfill({ status: 404, json: { detail: 'Job not found' } }))
  await line(page).fill('only copy')
  await expect(page.getByText(/No longer in History/)).toBeVisible()
  await expect(line(page)).toHaveValue('only copy')
  await expect.poll(() => draftText(page)).toContain('only copy')
})

test('recovered text whose transcript was deleted elsewhere can be saved with its audio', async ({ page }) => {
  await engine(page)
  await transcribe(page)
  await page.route('**/api/jobs/job-1**', route => route.fulfill({ status: 404, json: { detail: 'Job not found' } }))
  await line(page).fill('only copy')
  await expect(page.getByText(/No longer in History/)).toBeVisible()
  await expect.poll(() => draftText(page)).toContain('only copy')
  await page.reload()
  await page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(line(page)).toHaveValue('only copy')
  await pickAudio(page, 'again.wav')
  await expect(page.locator('.file-copy strong')).toHaveText('again.wav')
  await expect(line(page)).toHaveValue('only copy')
  await saveProject(page)
  await line(page).fill('later edit')
  await expect.poll(() => draftText(page)).toContain('later edit')
  await page.reload(); await openProject(page)
  await expect(line(page)).toHaveValue('later edit')
})

const savesFail = (page: Page) => page.route('**/api/jobs/job-1/segments', route => route.fulfill({ status: 503, json: { detail: 'down' } }))
const leftover = (text: string, owner: string) => ({ owner, jobId: 'job-1', baseline: rows.map((row, i) => ({ ...row, id: String(i) })), segments: rows.map((row, i) => ({ ...row, id: String(i), text: i ? row.text : text })), savedAt: 1, editedAt: null })
async function openWithLeftovers(page: Page, ...drafts: unknown[]) {
  await page.goto('/')
  await page.evaluate(list => localStorage.setItem('sttStudio.draft', JSON.stringify(list)), drafts)
  await page.reload()
  await expect(page.getByText('Recovered unsaved edits')).toBeVisible()
}

test('restoring a second recovered draft of a transcript keeps the first', async ({ page }) => {
  await engine(page); await savesFail(page)
  await openWithLeftovers(page, leftover('words one', 'gone-1/workspace'), leftover('words two', 'gone-2/workspace'))
  const restore = page.getByRole('button', { name: 'Restore', exact: true })
  await restore.click()
  await expect(line(page)).toHaveValue(/^words /)
  const first = await line(page).inputValue(), second = first === 'words one' ? 'words two' : 'words one'
  await restore.click()
  await expect(line(page)).toHaveValue(second)
  await expect(restore).toBeVisible()
  expect(await draftText(page)).toContain(first)
  // Discarding the one on offer leaves the text being edited alone.
  await page.getByRole('button', { name: 'Discard', exact: true }).click()
  await expect.poll(() => draftText(page)).not.toContain(first)
  expect(await draftText(page)).toContain(second)
})

test('a recovery notice goes away once another window discarded or restored the draft', async ({ page, context }) => {
  await engine(page)
  const other = await context.newPage()
  await engine(other)
  for (const answer of ['Discard', 'Restore']) {
    await openWithLeftovers(page, leftover('left over', 'gone/workspace'))
    await other.goto('/')
    await expect(other.getByText('Recovered unsaved edits')).toBeVisible()
    await page.getByRole('button', { name: answer, exact: true }).click()
    await expect(other.getByText('Recovered unsaved edits')).toBeHidden()
  }
})

test('a draft discarded while the engine is slow to answer stays discarded', async ({ page }) => {
  const { job } = await engine(page)
  await openWithLeftovers(page, leftover('left over', 'gone/workspace'))
  let answered = false
  await page.route(/\/api\/jobs\/job-1$/, async route => { await new Promise(done => setTimeout(done, 400)); await route.fulfill({ json: job }); answered = true })
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await page.getByRole('button', { name: 'Discard', exact: true }).click()
  await expect.poll(() => answered).toBe(true)
  await page.waitForTimeout(200)
  await expect(page.getByText('Recovered unsaved edits')).toBeHidden()
})

test('edits carried on in History while saves fail are not offered again as recovered', async ({ page }) => {
  await engine(page); await transcribe(page); await savesFail(page)
  await line(page).fill('typed in the workspace')
  await expect.poll(() => draftText(page)).toContain('typed in the workspace')
  await history(page); await openJob(page)
  await line(page).fill('typed in History')
  await workspace(page)
  await expect(line(page)).toHaveValue('typed in History')
  await expect.poll(() => draftText(page)).not.toContain('typed in the workspace')
  await expect(page.getByText('Recovered unsaved edits')).toBeHidden()
})

test('deleting a transcript leaves the edits another open window is still making', async ({ page, context }) => {
  await engine(page); await savesFail(page)
  await page.goto('/'); await history(page); await openJob(page)
  await line(page).fill('still being typed')
  await expect.poll(() => draftText(page)).toContain('still being typed')
  const other = await context.newPage()
  await engine(other)
  await other.goto('/'); await history(other)
  await other.getByRole('button', { name: /^Delete/ }).first().click()
  await other.getByRole('dialog').getByRole('button', { name: /^Delete/ }).click()
  await expect(other.getByRole('dialog')).toBeHidden()
  await other.waitForTimeout(300)
  expect(await draftText(other)).toContain('still being typed')
})

test('a save that fails after its transcript was left keeps the latest words, not the earlier ones', async ({ page }) => {
  await engine(page); await transcribe(page)
  await page.route('**/api/jobs/job-1/segments', async route => { await new Promise(done => setTimeout(done, 900)); await route.fulfill({ status: 503, json: { detail: 'down' } }) })
  await history(page); await openJob(page)
  const sent = page.waitForRequest('**/api/jobs/job-1/segments')
  await line(page).fill('first words')
  await sent  // that save is now on its way
  await line(page).fill('first words and more')
  await workspace(page)
  await expect(line(page)).toHaveValue('first words and more')
  await page.waitForTimeout(1200)
  await expect(page.getByText('Recovered unsaved edits')).toBeHidden()
  expect(await draftText(page)).toContain('first words and more')
})

test('one window never conflicts with itself when the engine comes back', async ({ page }) => {
  test.setTimeout(60_000)
  const { job } = await engine(page)
  let down = true
  await page.route('**/api/jobs/job-1/segments', route => {
    const body = route.request().postDataJSON()
    if (down) return route.fulfill({ status: 503, json: { detail: 'down' } })
    if (body.base_edited_at !== undefined && body.base_edited_at !== job.edited_at) return route.fulfill({ status: 409, json: { detail: 'Changed in another window' } })
    job.segments = body.segments; job.edited_at = (job.edited_at ?? 0) + 1
    return route.fulfill({ json: { edited_at: job.edited_at } })
  })
  await transcribe(page)
  const refused = page.waitForResponse(reply => reply.status() === 503)
  await line(page).fill('typed in the workspace')
  await refused
  await history(page); await openJob(page)
  await line(page).fill('typed in History')
  await expect.poll(() => draftText(page)).toContain('typed in History')
  await page.waitForTimeout(1500)
  down = false
  await expect.poll(() => job.segments[0].text, { timeout: 40_000 }).toBe('typed in History')
  await expect(page.getByRole('button', { name: 'Keep my edits' })).toBeHidden()
})
