# ADR 0070: AI modes audited on synthetic transcripts; the default NIM model is one that answers

Status: Accepted (2026-12-29).

## Context
The AI modes (summary, action items, cited summary, cited action items, speaker names, translation) had unit tests
with fake models and one live check on a single transcript. Nothing measured what a real model wrote for a range of
meetings. The live check had also only listed the models NIM serves, not asked each one a question.

## Decision
- `evaluation/chat_audit.py` runs every mode on six fixed synthetic transcripts and one translation, then checks each
  output with deterministic checks written independently of `backend/nim.py`: numbers and capitalised names the
  transcript does not contain, owners and due dates not stated in it, and cited quotes not word for word in the cited
  segments. The checks never judge style or accuracy; a person reads the report for that.
- Synthetic transcripts only. Real recordings are not sent to a model just to audit it.
- The default model is `qwen/qwen4-35b-a3b`, with one backup `nvidia/nemotron-3.5-lightning-30b-a3b`.
  `nvidia/nemotron-3-ultra-550b-a55b` is removed: NIM lists it, but chat completions return HTTP 404 "Function not
  found for account" on all seven configured keys (probed 2026-12-29). Every AI call used to try it first.
- The live check `test_every_model_in_the_chain_answers_a_chat_completion` sends each model in the chain a real
  completion, not only a listing.
- When the last model in a chain uses up the call's deadline, the user sees the "took too long" message, not that
  model's reply error. A two-model chain had lost this: the second model's timeout returned its own error.
- Plain prompts follow the cited prompts' owner rules: a speaker label is the owner when that speaker says they will
  do the task; a name someone is addressed by does not identify the speaker who replies (written as
  "Speaker 3 (addressed as Sam)"); a speaker is not given a name unless they introduce themselves; a nothing-to-report
  answer is one sentence.

## Evidence
Reports, all from `python -m evaluation.chat_audit`, with the raw outputs in `chat-audit-2026-12-29-raw.json`:
- `docs/reports/chat-audit-2026-12-29-before-prompt-fix.md`: 17 flags. Several were checker bugs (a phantom segment
  after the last one, "Two"/"Neither" read as names, a "due" in prose). Two were model gaps: a stated commitment
  written as "Owner not named", and "Speaker 2 is addressed as Sam" when nobody introduced themselves.
- `docs/reports/chat-audit-2026-12-29-after-first-fix.md`: 3 flags, all checker bugs. The plain action-items prompt
  still wrote "Owner: Speaker 2 (addressed as Sam)"-style identity claims, which the next prompt fixed.
- `docs/reports/chat-audit-2026-12-29-before-final-run.md`: 4 flags, all checker bugs (the "(addressed as Sam)" tag
  was read as a name; "due date" read as a due field). The cosmetic "No action items found" plus bullets remained.
  Its log shows every call on key 1 getting HTTP 404 from the default model before falling back.
- `docs/reports/chat-audit-2026-12-29.md`: the final run, after the default-model change, 0 flags. All 30 model answers
  came from `qwen/qwen4-35b-a3b` with no 404 in the log. Read by a person: owners, identities and the injection case are
  correct, the no-action-items answer is one sentence, and the translation kept the numbers and labels.

## Consequences
- Checks are a floor, not a measure of quality. The known blind spot is identity: a name that appears in the
  transcript passes the name check even if it is attached to the wrong speaker. The report is the place to catch that.
- Owner attribution in the plain action-items mode can now name a speaker label. A name that is only addressed is
  written as addressed, so no mode asserts an identity the transcript does not give.
- The default model changed for every installation. Output quality on the six fixtures is what the report records;
  no benchmark compares it with the retired default, which never answered on these accounts.
- The chat audit does not run in CI: it calls NVIDIA NIM with the configured keys and costs tokens. Run it when a
  prompt or the model chain changes.
