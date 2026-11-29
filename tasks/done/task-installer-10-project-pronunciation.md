# Task: Installer 10 - project pronunciation dictionary

**Status:** Completed. Implemented and reviewed 2026-11-29 (independent
review: no blockers; follow-up fixes: any loader failure keeps the speech, a
UTF-8 BOM is refused with its own message). Human check passed (owner,
2026-11-29): ZA-mok / za-MOK heard as marked, the Latin term in its spoken
form.
**Story:** `story-installer-and-workspaces.md`, task 10 (decisions 9, 11).
**Predecessor:** `tasks/done/task-installer-6-mcp-project-binding.md`
(`ProjectContext` travels with every `speak` request as
`VoiceGuideRequest.project`).
**Kind:** project-local data file, pure text transform at the voice-guide
speech seam, one engine-boundary rule. Pure logic plus one short human check
of Silero stress marks.

## Summary

A project may ship `.jarvis.local/pronunciation.toml`: its terms and how to say
them. When the MCP voice guide speaks for a request bound to that project,
every whole-word occurrence of a term in the text to be spoken is replaced by
its spoken form, optionally with a Silero stress mark. The journal keeps the
original text.

## Why this exists

Project vocabulary (product names, Latin identifiers, Russian words with an
ambiguous stress) is mispronounced by the generic number and Latin conversion
of the Russian route. Decision 9 puts a pronunciation dictionary in the
project; decision 11 makes the MCP voice guide its first consumer, reading the
project from the per-request context that task 6 added.

## Current state (verified 2026-11-29 on `main`, commit `66863e9`)

- The voice guide decides the text to speak in `VoiceGuideService._speak` /
  `_text_to_speak` (`dialog/voice_guide.py`): the caller's `spoken_text`
  (origin `caller`), the canvas itself (`verbatim`), or the generated spoken
  derivative (`derivative`). It then plays
  `TextReply(text, speech_language, emphasis_trusted=...)` through
  `ReplayPlayer`, which segments by language and calls the engine per unit
  (`audio/replay.py`).
- The journal records the canvas and the derivative from the request and the
  item (`_journal`), not from the text handed to `TextReply`.
- `SileroEngine.synthesize` (`audio/tts_silero.py`) runs, on the `ru` route,
  `normalize_numbers` then `transliterate_latin`, then the emphasis policy
  (`*word*` markers kept or stripped). `PiperEngine` strips emphasis markers
  (`audio/tts_piper.py`). Nothing handles `+`: today a `+` reaches Silero
  as is.
- No pronunciation data exists anywhere in the code.
- `ProjectContext(id, name, root)` (`project/context.py`) is on every bound
  request; `None` means no project.

## Design

- **File.** `<project>/.jarvis.local/pronunciation.toml`, optional. One table:

  ```toml
  [terms]
  "Kubernetes" = "кубернетис"
  "Jarvis" = "Джарвис"
  "замок" = "зам+ок"
  ```

  Strict schema, like `project.toml`: only `[terms]`; keys and values are
  non-empty strings without control characters; key at most 100 characters,
  value at most 200, at most 500 entries, file at most 64 KiB. Keys that
  differ only by case are a duplicate and refused. A `+` in a value is
  allowed only directly before a Cyrillic vowel inside a word (the stress
  mark); any other `+` in a value is refused.
- **Loading.** A pure parser returns a `PronunciationDictionary` or raises a
  typed error naming the file and, where relevant, the key. A missing file is
  an empty dictionary. The voice guide reads it for each request bound to a
  project, in a thread (the file is small; fresh reads mean an edit applies to
  the next call without a restart). An invalid file is logged as a warning
  naming the file and the problem, and that request is spoken without a
  dictionary; speech is never refused because of it.
- **Applying.** One function `apply(text) -> text`: every whole-word,
  case-insensitive (Unicode casefold) occurrence of a key is replaced by its
  value. Whole word = not preceded or followed by a letter, digit, or
  underscore, so `*Kubernetes*` emphasis markers and punctuation around a term
  are kept. Longest key first, one pass: a replaced value is never matched
  again. Applied in `_speak` to the text from `_text_to_speak`, for all three
  origins, before `TextReply` is built. The journal, the derivative stored in
  metadata, and the canvas are unchanged.
- **Stress marks at the engine boundary.** A stress mark is a `+` directly
  before a Cyrillic vowel inside a word. The Silero `ru` route passes it to
  the model (subject to the human check). Every other route (Piper, a
  non-`ru` Silero route) removes exactly those marks before synthesis, so
  `C++` or `2+2` are untouched. The rule lives next to `strip_emphasis` as a
  pure function with its own tests.
- **Trust (decision 3).** The dictionary needs no grant: it lives in Jarvis's
  own `.jarvis.local/`, it changes only what is spoken, and it is capped and
  strictly validated.

## Boundary

- Pronunciation only (decision 1). Project voice defaults (language,
  verbosity, default `speak` guidance) are a separate later card, together
  with story open question 2.
- Live voice-guide speech only (decision 4). Journal replay, standalone
  dialog speech, and personal-proxy speech do not use the dictionary. Replay
  of an MCP canvas would need the project's path, which the journal does not
  keep (only the id); revisit when task 4 stores project paths in the app
  home.
- No creation command and no UI; the file is written by hand.
- The guide pass prompt is unchanged: the model is not told the dictionary.

## Decisions (owner, 2026-11-29)

1. **Scope:** pronunciation only; voice defaults get their own card.
2. **Stress:** `+` before the stressed Cyrillic vowel is supported; non-Silero
   routes drop it. Needs one human check on Silero v5.
3. **Trust:** applies without a grant.
4. **Replay:** not applied on Journal replay; accepted gap until an
   id-to-path record exists.

## Acceptance criteria

- [x] A request bound to project P with a valid dictionary is spoken with
      every whole-word, case-insensitive term replaced; text inside words
      (`Jarvisy`) and unbound requests are untouched.
- [x] Longest term wins and replaced text is not matched again.
- [x] Emphasis markers around a term survive the replacement and still reach
      the Silero emphasis policy.
- [x] A missing file means no replacement; an invalid file (each schema rule
      above) is logged as a warning naming the file and the problem, and the
      request is spoken without a dictionary.
- [x] An edited dictionary applies to the next request without a restart.
- [x] Stress marks reach the Silero `ru` route and are removed on every other
      route; `C++` and `2+2` are unchanged on every route.
- [x] The journal event, its stored derivative, and the canvas keep the
      original text.
- [x] `PROJECT.md` records the file format, the seam, and the stress rule;
      README names the file.
- [x] Human check: one `speak` call bound to a project whose dictionary has a
      stress entry and a Latin term; the term is heard in its spoken form and
      the stress falls where marked. Self-sufficient per CLAUDE.md testing
      rule 4.
