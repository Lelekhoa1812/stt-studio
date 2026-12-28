# ADR 0011: Match Korean vocabulary fixes as whole words

Status: Accepted (2026-12-28)

## Context
Saved replacements match whole words in spaced scripts and substrings in scripts written
without spaces. Hangul was listed with those unspaced scripts, so a fix `서울` → `부산`
rewrote `서울시` to `부산시`. Korean is written with spaces between words. Japanese
`東京` matching inside `東京都` stays intentional.

## Decision
- Hangul is treated as a spaced script. Korean fixes use word edges, and a following Korean
  particle still counts as the same word: `서울에서` becomes `부산에서`.
- A longer word that only starts with the source, such as `서울시`, stays unchanged.
- Japanese, Chinese and Thai stay unspaced substring matches.
- Subtitle wrapping already treated Hangul as spaced; vocabulary matching now agrees.

## Consequences
- A Korean fix no longer rewrites a longer word that only starts with the source.
- Common attached particles (`에서`, `은`, stacked forms such as `에서도`) stay after the replacement.
