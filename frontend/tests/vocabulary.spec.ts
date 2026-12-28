import { expect, test, type Page } from '@playwright/test'
import { chooseSyntheticAudio, mockHealthAndModels } from './helpers'

async function mockWords(page: Page, start = { terms: ['Nguyen'], replacements: [{ from: 'axion', to: 'AXION' }] }) {
  const state = { words: start, puts: [] as unknown[], refuse: '' }
  await mockHealthAndModels(page)
  await page.route('**/api/vocabulary', route => {
    if (route.request().method() === 'PUT') {
      if (state.refuse) return route.fulfill({ status: 503, json: { detail: state.refuse } })
      state.words = route.request().postDataJSON()
      state.puts.push(state.words)
    }
    return route.fulfill({ json: state.words })
  })
  return state
}
const openPanel = (page: Page) => page.getByRole('heading', { name: 'Vocabulary and fixes' }).click()

test('adds and removes terms and fixes, keeping the focus in place', async ({ page }) => {
  const state = await mockWords(page)
  await page.goto('/')
  await openPanel(page)
  await page.getByRole('textbox', { name: 'New term' }).fill('  Kubernetes ')
  await page.getByRole('textbox', { name: 'New term' }).press('Enter')
  await expect(page.getByRole('list', { name: 'Saved terms' }).getByRole('listitem')).toHaveCount(2)
  await expect(page.getByRole('textbox', { name: 'New term' })).toHaveValue('')
  await page.getByRole('textbox', { name: 'Text to replace' }).fill('Axion')
  await page.getByRole('textbox', { name: 'Replace it with' }).fill('AXION Solutions')
  await page.getByRole('button', { name: 'Add fix' }).click()
  await expect(page.getByText('Saved the fix for “Axion”.')).toBeVisible()
  expect(state.words).toEqual({ terms: ['Nguyen', 'Kubernetes'], replacements: [{ from: 'Axion', to: 'AXION Solutions' }] })
  await page.getByRole('button', { name: 'Remove the term Nguyen' }).press('Enter')
  await expect(page.getByRole('button', { name: 'Remove the term Kubernetes' })).toBeFocused()
  await page.getByRole('button', { name: 'Remove the fix for Axion' }).press('Enter')
  await expect(page.getByRole('textbox', { name: 'Text to replace' })).toBeFocused()
  expect(state.words.replacements).toEqual([])
})

test('keeps what was typed and shows why a save failed', async ({ page }) => {
  const state = await mockWords(page)
  state.refuse = 'Storage is busy'
  await page.goto('/')
  await openPanel(page)
  await page.getByRole('textbox', { name: 'New term' }).fill('Kubernetes')
  await page.getByRole('button', { name: 'Add term' }).click()
  await expect(page.locator('.vocabulary-panel').getByRole('alert')).toHaveText('Storage is busy')
  await expect(page.getByRole('textbox', { name: 'New term' })).toHaveValue('Kubernetes')
  await expect(page.getByRole('list', { name: 'Saved terms' }).getByRole('listitem')).toHaveCount(1)
})

test('says how many fixes were applied beside restoring the original', async ({ page }) => {
  await mockHealthAndModels(page)
  await page.route('**/api/jobs', route => route.fulfill({ status: 202, json: { id: 'job-1', status: 'completed', edited_at: 5, segments: [{ start: 0, end: 1, text: 'AXION' }], info: { vocabulary_fixes: 2 }, speaker_names: {} } }))
  await page.goto('/')
  await chooseSyntheticAudio(page)
  await page.getByRole('button', { name: 'Transcribe audio' }).click()
  await expect(page.getByRole('button', { name: 'Restore the original' })).toBeVisible()
  await expect(page.getByText('2 fixes from your vocabulary applied when transcribed')).toBeVisible()
})

test('says Qwen3-ASR takes saved terms and Parakeet does not', async ({ page }) => {
  await mockWords(page)
  await page.route('**/api/models', route => route.fulfill({
    json: { default_model: 'small', compute_types: ['int8'], loaded_models: [], models: [
      { id: 'small', name: 'Small', family: 'Whisper', runtime: 'faster-whisper', capabilities: { computeTypes: true, beamSize: true, vad: true, initialPrompt: true, languageHint: 'codes' } },
      { id: 'mlx-community/Qwen3-ASR-0.6B-8bit', name: 'Qwen3-ASR 0.6B · MLX 8-bit', family: 'Qwen3-ASR (MLX conversion)', runtime: 'mlx-audio',
        capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: true, languageHint: 'names' } },
      { id: 'mlx-community/parakeet-tdt-0.6b-v3', name: 'Parakeet v3 (MLX)', family: 'Parakeet (MLX conversion)', runtime: 'mlx-audio',
        capabilities: { computeTypes: false, beamSize: false, vad: false, initialPrompt: false, languageHint: 'auto' } },
    ] },
  }))
  await page.goto('/')
  await openPanel(page)
  await expect(page.getByText('Only faster-whisper models take it.')).toHaveCount(0)
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('mlx-community/Qwen3-ASR-0.6B-8bit')
  await expect(page.getByText('The model selected now does not.')).toHaveCount(0)
  await page.getByRole('combobox', { name: /^Model/ }).selectOption('mlx-community/parakeet-tdt-0.6b-v3')
  await expect(page.getByText('The model selected now does not.')).toBeVisible()
})

test('does not save the same term twice in another case', async ({ page }) => {
  const state = await mockWords(page)
  await page.goto('/')
  await openPanel(page)
  await page.getByRole('textbox', { name: 'New term' }).fill('NGUYEN')
  await page.getByRole('textbox', { name: 'New term' }).press('Enter')
  await expect(page.getByRole('alert')).toContainText('“Nguyen” is already saved.')
  expect(state.puts).toEqual([])
})
