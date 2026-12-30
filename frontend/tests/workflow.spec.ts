import { expect, test, type Route } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels, syntheticWav } from './helpers'

const transcript = [
  { start: 0.25, end: 1.5, text: 'hello world', avg_logprob: -0.1, no_speech_prob: 0.01 },
  { start: 1.75, end: 3, text: 'local speech recognition', avg_logprob: -0.2, no_speech_prob: 0.02 },
]

async function completeJob(route: Route, pollCount: { value: number }) {
  pollCount.value += 1
  if (pollCount.value === 1) {
    await route.fulfill({ json: { id: 'job-test-1', status: 'running' } })
    return
  }
  await route.fulfill({ json: { id: 'job-test-1', status: 'completed', segments: transcript,
    info: { language: 'en', duration: 3 } } })
}

test.beforeEach(async ({ page }) => {
  await mockHealthAndModels(page)
})

test('announces through a live status region when a transcript search has no matches', async ({ page }) => {
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')

  const noMatches = page.getByRole('status').filter({ hasText: 'No matching lines' })
  await page.getByLabel('Search transcript').fill('hello')
  await expect(noMatches).toHaveCount(0)
  await page.getByLabel('Search transcript').fill('zzz-nothing')
  await expect(noMatches).toHaveText('No matching lines. Try another search.')
  await expect(noMatches).toHaveAttribute('aria-live', 'polite')
})

test('uploads synthetic audio, omits automatic language, edits a segment and exports SRT', async ({ page }) => {
  const submittedBodies: string[] = []
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    submittedBodies.push(route.request().postData() || '')
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await expect(page.getByLabel('Language')).toHaveValue('auto')
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
  expect(submittedBodies).toHaveLength(1)
  expect(submittedBodies[0]).not.toContain('name="language"')

  await page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' }).fill('hello edited world')
  await page.getByRole('button', { name: 'Export' }).click()
  await expect(page.getByRole('menu')).toBeVisible()
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('menuitem', { name: /SubRip captions/ }).click(),
  ])
  expect(download.suggestedFilename()).toBe('synthetic-silence.srt')
  const path = await download.path()
  expect(path).not.toBeNull()
  const { readFile } = await import('node:fs/promises')
  const contents = await readFile(path!, 'utf8')
  expect(contents).toContain('00:00:00,250 --> 00:00:01,500')
  expect(contents).toContain('hello edited world')
})

test('shows a submit error and allows retry with the selected file', async ({ page }) => {
  let submissions = 0
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    submissions += 1
    if (submissions === 1) {
      await route.fulfill({ status: 503, json: { detail: 'Model is still loading. Please retry.' } })
      return
    }
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('alert')).toContainText('Model is still loading. Please retry.')
  await expect(page.getByText('synthetic-silence.wav').first()).toBeVisible()

  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
  expect(submissions).toBe(2)
})

test('keyboard shortcut submits and Escape closes the export menu', async ({ page }) => {
  let submitted = false
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    submitted = true
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Open project' }).focus()
  await page.keyboard.press('Control+Enter')
  await expect.poll(() => submitted).toBe(true)
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
  await page.getByRole('button', { name: 'Export' }).click()
  await expect(page.getByRole('menu')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toBeHidden()
})

test('keeps the workspace usable at a narrow mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Transcription workspace' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeVisible()
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }))
  expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport + 1)
})


test('saves, restores after reload, and deletes a local project', async ({ page }) => {
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByLabel('Language').selectOption('vi')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('medium')
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await page.getByLabel('Compute type').selectOption('float16')
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  const segment = page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })
  await expect(segment).toHaveValue('hello world')
  await segment.fill('persisted synthetic transcript')

  await page.getByRole('button', { name: 'Save project', exact: true }).click()
  const saveDialog = page.getByRole('dialog', { name: 'Save a local project' })
  await saveDialog.getByLabel('Project name').fill('Synthetic browser project')
  await saveDialog.getByRole('button', { name: 'Save project', exact: true }).click()
  await expect(page.locator('.success-alert[role=status]')).toContainText('Project saved in this browser on this Mac.')

  // Reload this isolated Playwright context to prove the record survives a page restart.
  await page.reload()
  await page.getByRole('button', { name: 'Open project' }).click()
  const library = page.getByRole('dialog', { name: 'Local projects' })
  await expect(library.getByText('Synthetic browser project')).toBeVisible()
  await library.getByRole('button', { name: 'Open', exact: true }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' }))
    .toHaveValue('persisted synthetic transcript')
  await expect(page.getByText('synthetic-silence.wav').first()).toBeVisible()
  await expect(page.getByLabel('Language')).toHaveValue('vi')
  await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('medium')
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await expect(page.getByLabel('Compute type')).toHaveValue('float16')

  await page.getByRole('button', { name: 'Open project' }).click()
  const reopenedLibrary = page.getByRole('dialog', { name: 'Local projects' })
  await reopenedLibrary.getByRole('button', { name: 'Delete saved project Synthetic browser project' }).click()
  const deleteDialog = page.getByRole('dialog', { name: 'Delete saved project?' })
  await deleteDialog.getByRole('button', { name: 'Delete project', exact: true }).click()
  await expect(reopenedLibrary.getByRole('heading', { name: 'No saved projects yet' })).toBeVisible()
  await expect(reopenedLibrary.getByRole('heading', { name: 'Local projects', exact: true })).toBeFocused()

  await page.reload()
  await page.getByRole('button', { name: 'Open project' }).click()
  await expect(page.getByRole('dialog', { name: 'Local projects' }).getByRole('heading', { name: 'No saved projects yet' }))
    .toBeVisible()
})


test('protects unsaved transcript edits before removing audio', async ({ page }) => {
  let submissions = 0
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    submissions += 1
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  const segment = page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })
  await expect(segment).toHaveValue('hello world')
  await segment.fill('unsaved words to keep')

  await page.getByRole('button', { name: 'Remove selected audio' }).click()
  const dialog = page.getByRole('dialog', { name: 'Remove this audio?' })
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Control+Enter')
  await expect(dialog).toBeVisible()
  expect(submissions).toBe(1)
  await dialog.getByRole('button', { name: 'Keep working' }).click()
  await expect(segment).toHaveValue('unsaved words to keep')
  await expect(page.getByText('synthetic-silence.wav').first()).toBeVisible()

  await page.getByRole('button', { name: 'Remove selected audio' }).click()
  await page.getByRole('dialog', { name: 'Remove this audio?' })
    .getByRole('button', { name: 'Discard changes and remove audio' }).click()
  await expect(page.getByText('Your transcript will appear here')).toBeVisible()
  await expect(page.getByText('synthetic-silence.wav')).toHaveCount(0)
  expect(submissions).toBe(1)
})

test('a drop outside the dropzone keeps the page and the loaded audio', async ({ page }) => {
  await page.goto('/')
  await chooseSyntheticAudio(page)
  const url = page.url()
  const prevented = await page.evaluate(() => {
    const data = new DataTransfer()
    data.items.add(new File(['not loaded'], 'dropped-elsewhere.wav', { type: 'audio/wav' }))
    const over = new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: data })
    const drop = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: data })
    document.body.dispatchEvent(over)
    document.body.dispatchEvent(drop)
    return { over: over.defaultPrevented, drop: drop.defaultPrevented }
  })
  expect(prevented).toEqual({ over: true, drop: true })
  expect(page.url()).toBe(url)
  await expect(page.getByText('synthetic-silence.wav').first()).toBeVisible()
  await expect(page.getByText('dropped-elsewhere.wav')).toHaveCount(0)
})

test('shows the total audio length before Play is pressed', async ({ page }) => {
  // A generated five-second mono WAV of silence, so the total is non-zero and readable as 00:00:05.
  const sampleRate = 8_000, seconds = 5, dataLength = sampleRate * seconds * 2
  const header = Buffer.alloc(44)
  header.write('RIFF', 0); header.writeUInt32LE(36 + dataLength, 4); header.write('WAVE', 8); header.write('fmt ', 12)
  header.writeUInt32LE(16, 16); header.writeUInt16LE(1, 20); header.writeUInt16LE(1, 22); header.writeUInt32LE(sampleRate, 24)
  header.writeUInt32LE(sampleRate * 2, 28); header.writeUInt16LE(2, 32); header.writeUInt16LE(16, 34); header.write('data', 36); header.writeUInt32LE(dataLength, 40)
  await page.goto('/')
  await page.locator('input[type="file"][accept^="audio"]:not([multiple])').setInputFiles({
    name: 'five-seconds.wav', mimeType: 'audio/wav', buffer: Buffer.concat([header, Buffer.alloc(dataLength)]),
  })
  await expect(page.getByRole('button', { name: 'Play' })).toBeVisible()
  await expect(page.locator('.audio-track-top')).toContainText('00:00:00 / 00:00:05')
  await expect(page.getByLabel('Audio position')).toHaveAttribute('max', '5')
})

test('rejects a zero-byte recording without selecting it or starting a job', async ({ page }) => {
  let submissions = 0
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    submissions += 1
    await route.fulfill({ status: 202, json: { id: 'job-empty-1', status: 'queued' } })
  })
  await page.goto('/')
  await page.locator('input[type="file"][accept^="audio"]:not([multiple])').setInputFiles({
    name: 'empty-recording.wav', mimeType: 'audio/wav', buffer: Buffer.alloc(0),
  })
  await expect(page.getByRole('alert')).toContainText('This file is empty. Choose a recording that contains audio.')
  await expect(page.getByRole('heading', { name: 'Choose an audio file' })).toBeVisible()
  await expect(page.getByText('empty-recording.wav')).toHaveCount(0)
  await expect(page.getByText('Ready to transcribe')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeDisabled()
  expect(submissions).toBe(0)
})

test('shows project controls with accessible names on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await chooseSyntheticAudio(page)

  await expect(page.getByRole('button', { name: 'Open project' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Save project' })).toBeVisible()
  await page.getByRole('button', { name: 'Open project' }).click()
  await expect(page.getByRole('dialog', { name: 'Local projects' })).toBeVisible()
})

test('tracks loaded state for the selected model and compute pair', async ({ page }) => {
  let loadedModels = [{ model: 'small', compute_type: 'int8' }]
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8', 'float16', 'float32'], cached_models: [], loaded_models: loadedModels },
  }))
  await page.route('**/api/models/load', async route => {
    const selection = route.request().postDataJSON() as { model: string; compute_type: string }
    loadedModels = [...loadedModels.filter(item => item.model !== selection.model || item.compute_type !== selection.compute_type), selection]
    await route.fulfill({ json: { model: selection.model, compute_type: selection.compute_type, loaded: true, warmup: 'complete' } })
  })

  await page.goto('/')
  await expect(page.getByText('Model loaded and ready')).toBeVisible()
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await page.getByLabel('Compute type').selectOption('float16')
  await expect(page.getByText('Not loaded for float16')).toBeVisible()
  await page.getByRole('button', { name: /Load and warm model/ }).click()
  await expect(page.getByText('Model loaded and ready')).toBeVisible()

  await page.getByRole('combobox', { name: /^Model/ }).selectOption('medium')
  await expect(page.getByText('Not loaded for float16')).toBeVisible()
})

test('shows the curated model family catalog and warms a custom CTranslate2 model on demand', async ({ page }) => {
  let selected = ''
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [], models: [
      { id: 'small', name: 'Small', family: 'whisper', publisher: 'SYSTRAN', family_publisher: 'OpenAI', publisher_url: 'https://huggingface.co/Systran', source_url: 'https://huggingface.co/Systran/faster-whisper-small', license: 'MIT', runtime: 'faster-whisper' },
      { id: 'Systran/faster-distil-whisper-large-v3', name: 'Distil-Whisper Large v3', family: 'distil-whisper', publisher: 'Systran', publisher_url: 'https://huggingface.co/Systran', source_url: 'https://huggingface.co/Systran/faster-distil-whisper-large-v3', license: 'MIT', runtime: 'faster-whisper' },
    ] },
  }))
  await page.route('**/api/models/load', async route => {
    selected = route.request().postDataJSON().model
    await route.fulfill({ json: { model: selected, compute_type: 'int8', loaded: true, warmup: 'complete' } })
  })
  await page.goto('/')
  await expect(page.getByRole('link', { name: 'Open SYSTRAN profile on Hugging Face' })).toHaveAttribute('href', 'https://huggingface.co/Systran')
  await expect(page.getByText('Upstream: OpenAI')).toBeVisible()
  await expect(page.getByRole('combobox', { name: /^Model/ })).toContainText('Distil-Whisper Large v3')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('Systran/faster-distil-whisper-large-v3')
  await expect(page.getByText('distil-whisper', { exact: true })).toBeVisible()
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await page.getByPlaceholder('owner/model (CTranslate2 Whisper)').fill('team/custom-whisper')
  await page.getByRole('button', { name: 'Add custom model' }).click()
  await page.getByRole('button', { name: /Load and warm model/ }).click()
  await expect(page.getByText('Model is ready on this Mac.')).toBeVisible()
  expect(selected).toBe('team/custom-whisper')
})

test('remembers the chosen model after a reload, until the engine no longer offers it', async ({ page }) => {
  let models = [{ id: 'small', name: 'Small' }, { id: 'turbo', name: 'Turbo' }], offline = false
  await page.route('**/api/models', route => offline ? route.abort() : route.fulfill({ json: { default_model: 'small', models, compute_types: ['int8'], cached_models: [], loaded_models: [] } }))
  const choice = page.getByRole('combobox', { name: /^Model/ })
  await page.goto('/')
  await expect(choice).toHaveValue('small')
  await choice.selectOption('turbo')
  await page.reload()
  await expect(choice).toHaveValue('turbo')
  offline = true
  await page.reload()
  await expect(choice).toHaveValue('turbo')
  offline = false; models = [{ id: 'small', name: 'Small' }]
  await page.reload()
  await expect(choice).toHaveValue('small')
  await expect(choice.locator('option')).toHaveCount(1)
  // An engine that lists no models at all gets the built-in list, which must not hide the old choice.
  await page.evaluate(() => window.localStorage.setItem('sttStudio.model', '{"id":"turbo","custom":false}'))
  models = []
  await page.reload()
  await expect(choice).toHaveValue('small')
})

test('remembers a custom model after a reload', async ({ page }) => {
  await page.goto('/')
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await page.getByPlaceholder('owner/model (CTranslate2 Whisper)').fill('team/custom-whisper')
  await page.getByRole('button', { name: 'Add custom model' }).click()
  await page.reload()
  await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('team/custom-whisper')
  // Damaged or hostile storage falls back to the default.
  for (const saved of ['{', '{"id":7}', '{"id":"../x y","custom":true}']) {
    await page.evaluate(value => window.localStorage.setItem('sttStudio.model', value), saved)
    await page.reload()
    await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('small')
  }
})

test('keeps a custom model selected and listed after the 15 second model refresh', async ({ page }) => {
  let modelRequests = 0
  await page.route('**/api/models', route => {
    modelRequests += 1
    return route.fulfill({ json: { default_model: 'small', compute_types: ['int8'], cached_models: [], loaded_models: [] } })
  })
  await page.clock.install()
  await page.goto('/')
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await page.getByPlaceholder('owner/model (CTranslate2 Whisper)').fill('team/custom-whisper')
  await page.getByRole('button', { name: 'Add custom model' }).click()
  await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('team/custom-whisper')

  const before = modelRequests
  await page.clock.runFor(16_000)
  await expect.poll(() => modelRequests).toBeGreaterThan(before)
  await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('team/custom-whisper')
  await expect(page.getByRole('combobox', { name: /^Model/ }).locator('option', { hasText: 'team/custom-whisper' })).toHaveCount(1)
})

test('ignores transcription shortcut while save and rerun dialogs are open', async ({ page }) => {
  let submissions = 0
  const polls = { value: 0 }
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    submissions += 1
    await route.fulfill({ status: 202, json: { id: 'job-test-1', status: 'queued' } })
  })
  await page.route('**/api/jobs/job-test-1', route => completeJob(route, polls))

  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Save project' }).click()
  const saveDialog = page.getByRole('dialog', { name: 'Save a local project' })
  await expect(saveDialog).toBeVisible()
  await page.keyboard.press('Control+Enter')
  await expect(saveDialog).toBeVisible()
  expect(submissions).toBe(0)
  await page.keyboard.press('Escape')
  await expect(saveDialog).toBeHidden()

  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  const rerunDialog = page.getByRole('dialog', { name: 'Run transcription again?' })
  await expect(rerunDialog).toBeVisible()
  await page.keyboard.press('Control+Enter')
  await expect(rerunDialog).toBeVisible()
  expect(submissions).toBe(1)
  await rerunDialog.getByRole('button', { name: 'Keep current transcript' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
})

test('hides Whisper-only controls for an MLX runtime model and loads it with the native compute sentinel', async ({ page }) => {
  let loadBody: { compute_type?: string; runtime?: string } = {}
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [],
      runtime_capabilities: {}, models: [
        { id: 'small', name: 'Small', family: 'Whisper', runtime: 'faster-whisper', capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' } },
        { id: 'mlx-community/parakeet-tdt-0.6b-v3', name: 'Parakeet v3 (MLX)', family: 'Parakeet (MLX conversion)', runtime: 'mlx-audio',
          publisher: 'mlx-community', publisher_url: 'https://huggingface.co/mlx-community', license: 'CC-BY-4.0',
          capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: false, languageHint: 'auto' } },
      ] },
  }))
  await page.route('**/api/models/load', async route => {
    loadBody = route.request().postDataJSON()
    await route.fulfill({ json: { model: loadBody, loaded: true, warmup: 'complete' } })
  })
  await page.goto('/')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('mlx-community/parakeet-tdt-0.6b-v3')
  await expect(page.getByLabel('Language')).toBeDisabled()
  await expect(page.getByText('This model detects the language on its own.')).toBeVisible()
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await expect(page.getByLabel('Compute type')).toHaveCount(0)
  await expect(page.getByText('Beam size')).toHaveCount(0)
  await expect(page.getByText('Voice activity detection')).toHaveCount(0)
  await expect(page.getByText('Vocabulary hint')).toHaveCount(0)
  await page.getByRole('button', { name: /Load and warm model/ }).click()
  await expect(page.getByText('Model is ready on this Mac.')).toBeVisible()
  expect(loadBody.compute_type).toBe('native')
  expect(loadBody.runtime).toBe('mlx-audio')
})

test('Qwen shows the vocabulary hint and sends it with the job', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [],
      models: [
        { id: 'small', name: 'Small', family: 'Whisper', runtime: 'faster-whisper', capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' } },
        { id: 'mlx-community/Qwen3-ASR-0.6B-8bit', name: 'Qwen3-ASR 0.6B · MLX 8-bit', family: 'Qwen3-ASR (MLX conversion)', runtime: 'mlx-audio',
          capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: true, languageHint: 'names' } },
      ] },
  }))
  const jobBodies: string[] = []
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    jobBodies.push(route.request().postData() || '')
    await route.fulfill({ status: 202, json: { id: 'job-qwen-1', status: 'completed', segments: transcript, info: { language: 'en' } } })
  })
  await page.goto('/')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('mlx-community/Qwen3-ASR-0.6B-8bit')
  await page.locator('summary').filter({ hasText: 'Advanced options' }).click()
  await expect(page.getByText('Vocabulary hint')).toBeVisible()
  await page.getByLabel(/Vocabulary hint/).fill('Kubernetes')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
  expect(jobBodies).toHaveLength(1)
  expect(jobBodies[0]).toContain('name="initial_prompt"')
  expect(jobBodies[0]).toContain('Kubernetes')
  expect(jobBodies[0]).not.toContain('name="beam_size"')
})

test('keeps single-file Transcribe disabled with a reason while a batch runs', async ({ page }) => {
  let finished = false
  const batchState = () => finished
    ? { id: 'batch-busy-1', total: 1, done: true, counts: { queued: 0, running: 0, completed: 1, failed: 0, cancelled: 0 },
      jobs: [{ id: 'j-busy-1', filename: 'batch-one.wav', status: 'completed', batch_id: 'batch-busy-1', progress: null, error: null, segments: [], info: null }] }
    : { id: 'batch-busy-1', total: 1, done: false, counts: { queued: 0, running: 1, completed: 0, failed: 0, cancelled: 0 },
      jobs: [{ id: 'j-busy-1', filename: 'batch-one.wav', status: 'running', batch_id: 'batch-busy-1', progress: 20, error: null, segments: [], info: null }] }
  await page.route('**/api/batches', route => route.fulfill({ status: 202, json: batchState() }))
  await page.route(/\/api\/batches\/batch-busy-1(\?|$)/, route => route.fulfill({ json: batchState() }))
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeEnabled()

  await page.getByLabel('Batch audio files').setInputFiles({ name: 'batch-one.wav', mimeType: 'audio/wav', buffer: syntheticWav() })
  await page.getByRole('button', { name: 'Start batch (1)' }).click()
  await expect(page.getByText('0 of 1 complete')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeDisabled()
  await expect(page.getByText('A batch is running')).toBeVisible()

  finished = true
  await expect(page.getByText('1 of 1 complete')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Transcribe audio' })).toBeEnabled()
  await expect(page.getByText('A batch is running')).toHaveCount(0)
})

test('shows a readable batch network error during polling and clears it once the engine answers', async ({ page }) => {
  let offline = false
  const running = { id: 'batch-net-1', total: 1, done: false, counts: { queued: 0, running: 1, completed: 0, failed: 0, cancelled: 0 },
    jobs: [{ id: 'j-net-1', filename: 'net-one.wav', status: 'running', batch_id: 'batch-net-1', progress: 30, error: null, segments: [], info: null }] }
  await page.route('**/api/batches', route => route.fulfill({ status: 202, json: running }))
  await page.route(/\/api\/batches\/batch-net-1(\?|$)/, route => offline ? route.abort() : route.fulfill({ json: running }))
  await page.goto('/')
  await page.getByLabel('Batch audio files').setInputFiles({ name: 'net-one.wav', mimeType: 'audio/wav', buffer: syntheticWav() })
  await page.getByRole('button', { name: 'Start batch (1)' }).click()
  await expect(page.getByText('0 of 1 complete')).toBeVisible()

  offline = true
  const alert = page.locator('.batch-panel').getByRole('alert')
  await expect(alert).toContainText('Can’t reach the local transcription service')
  await expect(alert).not.toContainText('Failed to fetch')

  offline = false
  await expect(alert).toHaveCount(0)
  await expect(page.getByText('0 of 1 complete')).toBeVisible()
})

test('shows the model size and a first-download notice only for models that are not cached', async ({ page }) => {
  const whisper = (id: string, name: string, extra: Record<string, unknown>) => ({ id, name, family: 'Whisper', runtime: 'faster-whisper',
    capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' }, ...extra })
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [], models: [
      whisper('small', 'Small', { size: '500 MB', cached: false }),
      whisper('medium', 'Medium', { cached: false }),
      whisper('base', 'Base', { size: '150 MB', cached: true }),
    ] },
  }))
  await page.goto('/')
  // A first visit starts on the downloaded model; the notice is for one the person picks that is not.
  await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('base')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('small')
  await expect(page.locator('.model-provenance').getByText('Size 500 MB', { exact: true })).toBeVisible()
  await expect(page.getByText('First use downloads this model (500 MB) from Hugging Face.')).toBeVisible()

  await page.getByRole('combobox', { name: /^Model/ }).selectOption('medium')
  await expect(page.locator('.model-provenance').getByText('Size unknown', { exact: true })).toBeVisible()
  await expect(page.getByText('First use downloads this model (size unknown) from Hugging Face.')).toBeVisible()

  await page.getByRole('combobox', { name: /^Model/ }).selectOption('base')
  await expect(page.locator('.model-provenance').getByText('Size 150 MB', { exact: true })).toBeVisible()
  await expect(page.getByText('First use downloads')).toHaveCount(0)
})

test('a FreeRouter-hosted speech model names its provider and has no download or load control', async ({ page }) => {
  const whisper = (id: string, name: string, extra: Record<string, unknown>) => ({ id, name, family: 'Whisper', runtime: 'faster-whisper',
    capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' }, ...extra })
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'base', compute_types: ['int8'], loaded_models: [], models: [
      whisper('base', 'Base', { size: '150 MB', cached: true }),
      { id: 'fish/transcribe-2-pro', name: 'Fish Transcribe 2 Pro', family: 'FreeRouter hosted speech', runtime: 'freerouter-cloud',
        publisher: 'Fish Audio', source_url: 'https://fish.audio', size: null, cached: false,
        capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: false, languageHint: 'auto', hosted: true, approximateTimes: true } },
    ] },
  }))
  await page.goto('/')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('fish/transcribe-2-pro')
  await expect(page.getByText('Hosted by FreeRouter · nothing to download')).toBeVisible()
  await expect(page.locator('.model-provenance').getByText('Fish Audio via FreeRouter', { exact: true })).toBeVisible()
  await expect(page.locator('.model-provenance').getByText('Size unknown')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Load and warm model/ })).toHaveCount(0)
  await expect(page.getByText('First use downloads')).toHaveCount(0)
})

test('ElevenLabs takes a language choice and Fish Transcribe ignores it', async ({ page }) => {
  const hosted = (id: string, name: string, publisher: string, languageHint: string) => ({ id, name, family: 'FreeRouter hosted speech',
    runtime: 'freerouter-cloud', publisher, source_url: `https://${publisher.toLowerCase()}.example`, size: null, cached: false,
    capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: false, languageHint, hosted: true, approximateTimes: true } })
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'elevenlabs/scribe_v2', compute_types: ['int8'], loaded_models: [], models: [
      hosted('elevenlabs/scribe_v2', 'ElevenLabs Scribe v2', 'ElevenLabs', 'codes'),
      hosted('fish/transcribe-2-pro', 'Fish Transcribe 2 Pro', 'Fish Audio', 'auto'),
    ] },
  }))
  await page.goto('/')
  const model = page.getByRole('combobox', { name: /^Model/ })
  const language = page.getByRole('combobox', { name: /^Language/ })
  await model.selectOption('elevenlabs/scribe_v2')
  await expect(language).toBeEnabled()
  await model.selectOption('fish/transcribe-2-pro')
  await expect(language).toBeDisabled()
  await expect(page.getByText('This model detects the language on its own.')).toBeVisible()
})

test('MLX single-file and batch requests omit the Whisper-only fields', async ({ page }) => {
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [], models: [
      { id: 'small', name: 'Small', family: 'Whisper', runtime: 'faster-whisper', capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' } },
      { id: 'mlx-community/parakeet-tdt-0.6b-v3', name: 'Parakeet v3 (MLX)', family: 'Parakeet (MLX conversion)', runtime: 'mlx-audio',
        capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: false, languageHint: 'auto' } },
    ] },
  }))
  const jobBodies: string[] = []
  await page.route('**/api/jobs', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    jobBodies.push(route.request().postData() || '')
    await route.fulfill({ status: 202, json: { id: 'job-mlx-1', status: 'completed', segments: transcript, info: { language: 'en' } } })
  })
  const batchBodies: string[] = []
  await page.route('**/api/batches', async route => {
    batchBodies.push(route.request().postData() || '')
    await route.fulfill({ status: 202, json: { id: 'batch-mlx-1', total: 1, done: true, counts: { queued: 0, running: 0, completed: 1, failed: 0, cancelled: 0 },
      jobs: [{ id: 'j-mlx-1', filename: 'synthetic-silence.wav', status: 'completed', batch_id: 'batch-mlx-1', progress: null, error: null, segments: transcript, info: null }] } })
  })
  await page.goto('/')
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('mlx-community/parakeet-tdt-0.6b-v3')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('textbox', { name: 'Transcript segment at 00:00:00' })).toHaveValue('hello world')
  expect(jobBodies).toHaveLength(1)
  expect(jobBodies[0]).toContain('mlx-audio')
  for (const field of ['beam_size', 'vad_filter', 'initial_prompt']) expect(jobBodies[0]).not.toContain(`name="${field}"`)

  await page.getByLabel('Batch audio files').setInputFiles({ name: 'batch-one.wav', mimeType: 'audio/wav', buffer: syntheticWav() })
  await page.getByRole('button', { name: 'Start batch (1)' }).click()
  await expect.poll(() => batchBodies.length).toBe(1)
  expect(batchBodies[0]).toContain('mlx-audio')
  for (const field of ['beam_size', 'vad_filter', 'initial_prompt']) expect(batchBodies[0]).not.toContain(`name="${field}"`)
})

test('filters the model list by family and keeps the selected model available', async ({ page }) => {
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [], models: [
      { id: 'small', name: 'Small', family: 'Whisper', runtime: 'faster-whisper', capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' } },
      { id: 'Systran/faster-distil-whisper-large-v3', name: 'Distil-Whisper Large v3', family: 'Distil-Whisper', runtime: 'faster-whisper' },
    ] },
  }))
  await page.goto('/')
  await page.getByLabel('Search list').fill('distil')
  // The selected model (small) stays listed so the select never loses its current value.
  await expect(page.getByRole('combobox', { name: /^Model/ }).locator('option', { hasText: 'Distil-Whisper Large v3' })).toHaveCount(1)
  await expect(page.getByRole('combobox', { name: /^Model/ }).locator('option')).toHaveCount(2)
  await page.getByLabel('Search list').fill('zzz-nothing')
  await expect(page.getByRole('combobox', { name: /^Model/ }).locator('option')).toHaveCount(1)
  await expect(page.getByRole('combobox', { name: /^Model/ })).toHaveValue('small')
})

test('cancels a running job, shows measured progress and keeps the partial transcript', async ({ page }) => {
  const partial = [transcript[0]]
  let cancelRequested = false
  await page.route('**/api/jobs', route => route.fulfill({ status: 202, json: { id: 'job-cancel-1', status: 'queued' } }))
  await page.route('**/api/jobs/job-cancel-1/cancel', route => {
    cancelRequested = true
    return route.fulfill({ json: { id: 'job-cancel-1', status: 'running', cancel_requested: true, progress: 33.3, segments: partial } })
  })
  await page.route('**/api/jobs/job-cancel-1', route => route.fulfill({ json: cancelRequested
    ? { id: 'job-cancel-1', status: 'cancelled', cancel_requested: true, progress: 33.3, segments: partial }
    : { id: 'job-cancel-1', status: 'running', cancel_requested: false, progress: 33.3, segments: partial } }))
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: /Transcribe audio/ }).click()
  await expect(page.getByText('33.3%')).toBeVisible()
  await expect(page.getByText('Live partial transcript')).toBeVisible()
  await expect(page.getByText('hello world')).toBeVisible()
  await page.getByRole('button', { name: 'Cancel transcription' }).click()
  await expect(page.locator('.progress-status').getByText('Cancelling…')).toBeVisible()
  await expect(page.getByText('Transcription cancelled. Kept 1 segment transcribed so far.')).toBeVisible()
  await expect(page.getByLabel('Transcript segment at 00:00:00')).toHaveValue('hello world')
  await expect(page.getByRole('button', { name: /Transcribe audio/ })).toBeEnabled()
  await expect(page.getByRole('button', { name: /Transcribe audio/ })).toBeFocused()
})

test('exports a portable project file and imports it into a fresh session', async ({ page }) => {
  await page.route('**/api/jobs', route => route.fulfill({ status: 202, json: { id: 'job-export-1', status: 'completed', segments: transcript } }))
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: /Transcribe audio/ }).click()
  await expect(page.getByLabel('Transcript segment at 00:00:00')).toHaveValue('hello world')

  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download project file' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('synthetic-silence.sttproj')
  const exportedPath = await download.path()

  await page.reload()
  await expect(page.getByText('synthetic-silence.wav')).toHaveCount(0)
  await page.locator('input[aria-label="Project file to import"]').setInputFiles(exportedPath)
  await expect(page.getByText('Imported “synthetic-silence” from a project file.')).toBeVisible()
  await expect(page.getByText('synthetic-silence.wav').first()).toBeVisible()
  await expect(page.getByLabel('Transcript segment at 00:00:00')).toHaveValue('hello world')

  // A failed import must not leave the earlier success message beside the error.
  await page.locator('input[aria-label="Project file to import"]').setInputFiles({ name: 'broken.sttproj', mimeType: '', buffer: Buffer.from('plain text, not a project') })
  await expect(page.getByText('The file is not an STT Studio project.')).toBeVisible()
  await expect(page.getByText('Imported “synthetic-silence” from a project file.')).toHaveCount(0, { timeout: 1000 })
  await expect(page.getByLabel('Transcript segment at 00:00:00')).toHaveValue('hello world')
})

test('rejects a file that is not a project and keeps the current workspace', async ({ page }) => {
  await page.goto('/')
  await page.locator('input[aria-label="Project file to import"]').setInputFiles({
    name: 'notes.sttproj', mimeType: 'application/octet-stream', buffer: Buffer.from('plain text, not a project'),
  })
  await expect(page.getByText('The file is not an STT Studio project.')).toBeVisible()
  await expect(page.getByText('Choose an audio file')).toBeVisible()
})

test('runs a two-file batch, shows per-file status, reveals text and downloads results', async ({ page }) => {
  let polls = 0
  const job = (id: string, filename: string, status: string, extra: Record<string, unknown> = {}) => ({
    id, filename, status, batch_id: 'batch-1', progress: null, error: null, segments: [], info: null, ...extra,
  })
  const state = () => {
    polls += 1
    if (polls === 1) return { id: 'batch-1', total: 2, done: false, counts: { queued: 1, running: 1, completed: 0, failed: 0, cancelled: 0 },
      jobs: [job('j1', 'one.wav', 'running', { progress: 40 }), job('j2', 'two.wav', 'queued')] }
    if (polls === 2) return { id: 'batch-1', total: 2, done: false, counts: { queued: 0, running: 1, completed: 1, failed: 0, cancelled: 0 },
      jobs: [job('j1', 'one.wav', 'completed', { segments: transcript, info: { language: 'en' } }), job('j2', 'two.wav', 'running', { progress: 80 })] }
    return { id: 'batch-1', total: 2, done: true, counts: { queued: 0, running: 0, completed: 2, failed: 0, cancelled: 0 },
      jobs: [job('j1', 'one.wav', 'completed', { segments: transcript, info: { language: 'en' } }), job('j2', 'two.wav', 'completed', { segments: [transcript[1]] })] }
  }
  await page.route('**/api/batches', route => route.fulfill({ status: 202, json: { id: 'batch-1', total: 2, done: false, counts: { queued: 2, running: 0, completed: 0, failed: 0, cancelled: 0 }, jobs: [job('j1', 'one.wav', 'queued'), job('j2', 'two.wav', 'queued')] } }))
  // The panel polls without transcripts, then reads the full batch when another file has finished: only polls move this mock on.
  let current = state()
  polls = 0
  await page.route(/\/api\/batches\/batch-1(\?|$)/, route => { if (route.request().url().includes('segments=false')) current = state(); return route.fulfill({ json: current }) })
  await page.goto('/')
  await page.getByLabel('Batch audio files').setInputFiles([
    { name: 'one.wav', mimeType: 'audio/wav', buffer: syntheticWav() },
    { name: 'two.wav', mimeType: 'audio/wav', buffer: syntheticWav() },
  ])
  await expect(page.getByText('2 files ready')).toBeVisible()
  await page.getByRole('button', { name: 'Start batch (2)' }).click()
  await expect(page.getByText('1 of 2 complete')).toBeVisible()
  await expect(page.getByText('2 of 2 complete')).toBeVisible()
  await expect(page.locator('.batch-pill.pill-completed')).toHaveCount(2)
  await page.getByRole('button', { name: /show text/ }).first().click()
  await expect(page.getByText('local speech recognition')).toBeVisible()
  // Every download comes from the engine, so it holds the edits and speaker names saved in History.
  await expect(page.getByRole('link', { name: 'Results (JSON)' })).toHaveAttribute('href', '/api/batches/batch-1/export?format=json')
  await page.route(/\/api\/jobs\?/, route => route.fulfill({ json: { jobs: [], total: 0 } }))
  await page.route('**/api/storage', route => route.fulfill({ json: { data_dir: '/tmp', jobs: 0, batches: 1, bytes: 0 } }))
  current = { ...current, jobs: [job('j1', 'one.wav', 'completed', { segments: [{ ...transcript[0], text: 'corrected in History' }] }), current.jobs[1]] }
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Choose an audio file' })).toBeHidden()
  await page.getByRole('button', { name: 'Workspace', exact: true }).click()
  await expect(page.getByText('corrected in History')).toBeVisible()
  await page.getByRole('button', { name: 'New batch' }).click()
  await expect(page.getByText('No files selected')).toBeVisible()
})
