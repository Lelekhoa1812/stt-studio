# ADR 0032: Print NIM token counts from the CLI on stderr

Status: Accepted (2026-12-28)

## Context
The API and web app now keep and show the token counts NVIDIA NIM returned.
`stt_cli.py ai` and `translate` still printed only the result text, so a
plain CLI run hid those counts. `--json` already prints the full API body.

## Decision
- When the result includes readable `usage` counts, print the same token line
  on stderr.
- Leave stdout as the summary, cited items, or translation text.
- Leave `--json` as the full API body.

## Consequences
- A plain CLI run can see the same counts as the web app.
- Scripts that read stdout keep working.
- A price is still not printed, because NIM does not return one.
