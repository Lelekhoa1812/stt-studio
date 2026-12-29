import { expect, test } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels } from './helpers'

const person = { id: 'p1', name: 'Priya', created_at: 1, samples: 1 }

test('is off until turned on, and says what turning it off deletes', async ({ page }) => {
  await mockHealthAndModels(page)
  let state = { enabled: false, limit: 50, speakers: [] as typeof person[] }
  await page.route('**/api/known-speakers', route => route.fulfill({ json: state }))
  await page.route('**/api/known-speakers/enabled', route => {
    const on = route.request().postDataJSON().enabled
    state = { ...state, enabled: on, speakers: on ? [person] : [] }
    return route.fulfill({ json: state })
  })
  await page.goto('/')
  await page.getByRole('heading', { name: 'Known speakers' }).click()
  const box = page.getByRole('checkbox', { name: 'Recognise known speakers' })
  await expect(box).not.toBeChecked()
  await expect(page.getByText('biometric data')).toBeVisible()
  // Plain text on disk: the opt-in copy must say so, not only that the data stays on this Mac.
  await expect(page.getByText('stored on this Mac without encryption')).toBeVisible()
  await box.click()
  await expect(page.getByRole('textbox', { name: 'Saved name Priya' })).toBeVisible()
  await box.click()
  const dialog = page.getByRole('dialog', { name: 'Turn off speaker recognition?' })
  await expect(dialog).toContainText('voice fingerprint is deleted')
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await dialog.getByRole('button', { name: 'Turn off and delete' }).click()
  await expect(box).not.toBeChecked()
  await expect(page.getByText('All voice fingerprints were deleted.')).toBeVisible()
})

test('shows a recognised name that can be undone, and remembers a named voice', async ({ page }) => {
  await mockHealthAndModels(page)
  const rows = [{ start: 0.25, end: 1.5, text: 'hello world', speaker: 'Speaker 1' }, { start: 1.75, end: 3, text: 'good morning', speaker: 'Speaker 2' }]
  const saved: unknown[] = [], named: unknown[] = []
  await page.route('**/api/capabilities', route => route.fulfill({ json: { diarization: { available: true, reason: null } } }))
  await page.route('**/api/jobs', route => route.request().method() !== 'POST' ? route.continue() : route.fulfill({ status: 202, json: {
    id: 'job-v', status: 'completed', segments: rows, speaker_names: { 'Speaker 1': 'Priya' },
    info: { diarization: { status: 'completed', speakers: 2, recognised: { 'Speaker 1': 'Priya' } } } } }))
  await page.route('**/api/jobs/job-v/voices', route => route.fulfill({ json: { enabled: true, labels: ['Speaker 1', 'Speaker 2'] } }))
  await page.route('**/api/jobs/job-v/speaker-names', route => { named.push(route.request().postDataJSON().names); return route.fulfill({ json: { speaker_names: {} } }) })
  await page.route('**/api/known-speakers', route => { saved.push(route.request().postDataJSON()); return route.fulfill({ json: { enabled: true, limit: 50, speakers: [] } }) })
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Name for Speaker 1' })).toHaveValue('Priya')
  await expect(page.getByText('Recognised from a saved voice, so check it.')).toBeVisible()
  await page.getByRole('button', { name: 'Undo the recognised name for Speaker 1' }).press('Enter')
  await expect(page.getByRole('textbox', { name: 'Name for Speaker 1' })).toHaveValue('')
  await expect(page.getByRole('textbox', { name: 'Name for Speaker 1' })).toBeFocused()
  await expect.poll(() => named).toEqual([{ 'Speaker 1': '' }])
  await page.getByRole('textbox', { name: 'Name for Speaker 2' }).fill('Tom')
  await page.getByRole('button', { name: 'Remember this voice, Speaker 2' }).click()
  await expect(page.getByText('Saved the voice of Tom.')).toBeVisible()
  expect(saved).toEqual([{ job_id: 'job-v', label: 'Speaker 2', name: 'Tom' }])
})
