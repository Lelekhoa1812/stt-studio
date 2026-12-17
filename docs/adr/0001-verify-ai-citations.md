# ADR 0001: AI items must cite a quote that exists in the transcript

Status: Accepted (2026-12-17)

## Context
Summary and action items were free text with no link to what was said. Quotient shows that a statement is only worth
publishing when its quote resolves to the source. stt-studio sends transcript text to NVIDIA NIM, so a model can
paraphrase, invent, or be steered by text inside the transcript.

## Decision
The modes `summary_cited`, `action_items_cited` and `speaker_names` ask for JSON items with a quote and segment ids.
An item is kept only when each fragment of its quote (at least 6 characters, whole words, in order, optionally spanning
consecutive cited segments or using "...") is found in the cited segments. Owner, due date and names must appear in the
quote. Everything else is dropped and counted in `dropped`. Transcript lines are flattened and tag-like text is
defused before it reaches the prompt.

## Consequences
- Fewer items than free text, but each can be played from its timestamp. Measured live: 6 of 7 summary items and 5 of 6
  task items verified on a real recording.
- Summaries need the model's thinking mode to quote faithfully (about a minute); tasks and names do not.
- The model list is not stable: NIM returned HTTP 410 for two guessed fallbacks, so fallbacks are checked against
  `/v1/models` and the opt-in live test (`STT_STUDIO_REAL_NIM=1`).
- Citation ids index the list the client sent; they can go stale if the transcript is edited without re-running.
