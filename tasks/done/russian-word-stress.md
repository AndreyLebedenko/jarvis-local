# Investigate Russian word stress in Silero speech

Status: Completed. 2026-12-22.
Priority: Before [pronunciation profiles](../backlog/pronunciation-profiles.md).

The shared dictionary passed independent review with a follow-up fix for
quoted sentence boundaries. The owner confirmed both voices by ear using
the isolated engine's prepared text through the running MCP service.

Check whether Jarvis can correct word stress for Russian speech without
changing the journal text or sentence emphasis. Compare the existing
pronunciation dictionary and Silero stress marks with automatic stress.

Examples reported by the owner include "джарвИс" and "высоты голосА".
Verify the intended readings "Джа́рвис" and "высоты го́лоса" in context.
Check both Xenia and Eugene, including contexts where "голоса́" is plural.
Avoid unconditional replacements for ambiguous forms.

## Scope and acceptance

- Read an optional `pronunciation.toml` in the installation root once per
  Russian Silero engine. Reuse the current project dictionary format and limits.
- Apply terms only to synthesis input after normalization and transliteration.
  Preserve explicit stress, emphasis, literal plus signs and sentence boundaries.
  Keep the project dictionary, journal, other routes and playback unchanged.
- Test both readings of "голоса", an unmarked replay, missing and invalid
  settings, and the priority of a mark before the first vowel.
- Verify the patch in an isolated checkout and request independent review
  before integration. Listening with both speakers stays with the owner.
