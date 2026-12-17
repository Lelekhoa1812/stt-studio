import { expect, test } from '@playwright/test'
import { transcriptDigest } from '../src/lib/transcriptDigest'

// The same vectors as backend/tests/test_transcript_digest.py. A change to either side must change both.
test('matches the backend digest for the shared vectors', () => {
  expect(transcriptDigest([{ speaker: 'Alice', text: 'Hello there' }, { speaker: null, text: 'Café — ok' }])).toBe('c4201a83-31')
  expect(transcriptDigest([])).toBe('811c9dc5-0')
  expect(transcriptDigest([{ text: '\ud800x' }])).toBe('80205f79-5')
  expect(transcriptDigest([{ speaker: 'A', text: 'x' }])).toBe('842f0983-3')
  expect(transcriptDigest([{ speaker: 'A', text: 'x2' }])).toBe('c70c41a3-4')
})

test('ignores a missing speaker the same as an empty one', () => {
  expect(transcriptDigest([{ text: 'hi' }])).toBe(transcriptDigest([{ speaker: '', text: 'hi' }]))
})
