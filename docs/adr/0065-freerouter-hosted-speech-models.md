# ADR 0065: List the FreeRouter speech models beside the local ones

Status: Accepted (2026-12-29)

## Context
ADR 0064 added the FreeRouter speech adapter, but no job could reach it. Local models live in
`models/catalog.json`, which is grouped by family and requires a Hugging Face repository and licence
for every entry, and the model cache, downloads and the detail panel all assume those.

## Decision
- The two hosted models (`fish/transcribe-2-pro`, `elevenlabs/scribe_v2`) are described once, in
  `HOSTED_MODELS` in `backend/cloud_speech.py`. They are merged into `MODEL_CATALOG` as rows in the
  same shape, so the model list, the job validation and the OpenAI-compatible routes see them with no
  special path. They are not written into `catalog.json`, whose licence policy is Hugging Face specific.
- Runtime `freerouter-cloud` has capabilities `hosted: true` and `approximateTimes: true`, with no
  compute type, beam, VAD, prompt, language choice, translation or diarization. Speaker labels are
  refused for it, as they are for Qwen.
- The adapter is always registered. A hosted job without `FREEROUTER_API_KEY` is refused with 422 when
  the job is submitted, so nothing is uploaded and no job is created.
- Hosted models are left out of the model cache listing, so the storage panel never shows them as
  "Not cached". The detail panel says "Hosted by FreeRouter · nothing to download", names the provider,
  and shows no load button or download note. It says audio is sent to the provider.
- Hosted rows have `license: null` and `size: null`. The provider site, not a model card, is the link.

## Consequences
- Tests: 9 in `backend/tests/test_freerouter_speech.py` (adapter, list, key refusal, full job with
  three approximate pieces). Two Playwright tests cover the detail panel and the existing size notice.
- The existing expectations of the runtime list, the default adapter set and the cache listing were
  updated to include the hosted runtime or exclude hosted rows.
- Language is not offered for hosted models. Checked live on 2026-12-29 with an English clip:
  ElevenLabs Scribe v2 honours the `language` field (it reports `de` when asked for `de`) and rejects an
  unknown code such as `xx` with HTTP 400. Fish Transcribe 2 Pro ignores the field (it reports `en` for a
  `de` request and accepts `xx`). The picker therefore keeps auto-detect for both models.
- Timestamps are coarse: the gateway returns plain text only (its API contract says so), so each hosted
  row is one 100-second piece with approximate times.
- Both models are paid through FreeRouter's account credit (gateway contract, `docs/API_CONTRACTS.md`).
- The OpenAI-compatible routes (`/v1/models`, `/v1/audio/transcriptions`) offer a hosted model once a
  FreeRouter key is set, because it can run without a download. Without a key it is not offered.
- Live captions refuse hosted models with 422, because a caption repeats every few seconds and would
  upload the recording again and again. Batch and file jobs accept them. Diarization stays on local
  runtimes, as for Qwen.
