# ADR 0002: A local, consent-gated meeting bot

Status: Accepted (2026-12-17)

## Context
Recording a call needs a participant in it. Hosted bots (Fireflies, Fathom, Recall.ai) send audio to a vendor. Zoom's
Meeting SDK needs an approved Marketplace app to join external meetings, and Google's Meet Media API closes in January
2027, so browser automation is the practical route for Meet and Teams.

## Decision
`backend/meeting_bot.py` joins a Meet, Teams or Zoom web-client link as a named guest in a local Chromium, records the
remote audio inside the page (no virtual audio device), and logs who the page shows speaking. The log names diarized
voices only when one participant clearly dominates; ties and weak evidence stay "Speaker N".

## Safeguards
Explicit `consent=True`; bot name must say it is recording; a notice is posted in chat when possible; https links on the
platforms' own hosts only; private-network requests blocked; page-supplied audio and events are validated and capped.

## Consequences
- Join and speaker selectors are vendor-owned and will break; they are verified only against a mock page.
- Speaker names come from the page DOM and are hints, not proof.
- Recording consent law differs by Australian state; the bot cannot establish consent, only prompt for it.
