# Voice guide voices pronunciation replacements on the wrong route

Detected at commit 5eb3d1f (branch feature/installer-13-standalone-workspace),
while fixing the same defect in the standalone speech path.

## Symptoms

In `--mcp-mode` (voice guide, `speak` tool) with a project pronunciation
dictionary:

- With a single-language `[tts].language_mode` (for example `request`), the
  whole canvas goes to one voice. Dictionary `{"nginx": "энджин икс",
  "Kubernetes": "кубернетис"}`, text `First nginx, second Kubernetes.`:
  expected the Cyrillic forms on the `ru` route and the rest on `en`; actual
  `[("First энджин икс, second кубернетис.", "ru")]` (Latin words read by the
  Russian voice).
- With charset routing (`dynamic`), a spoken form that starts with a stress
  mark loses it: `{"okna": "+окна"}`, `Say okna now.` gives
  `[("Say +", "en"), ("окна", "ru"), ("now.", "en")]` instead of
  `[("Say", "en"), ("+окна", "ru"), ("now.", "en")]`.

## Suspected cause

`VoiceGuideService._speak` applies `ProjectPronunciation.apply` to the whole
text, which returns a plain string, then plays `TextReply(text,
speech_language)`. `ReplayPlayer._segment` segments it with
`new_speech_units(speech_language)` and never sees which stretches were
replaced. The standalone path now keeps the marks (`core/spoken_text.py`,
`PronunciationDictionary.pieces`, `audio/language_segments.segment_pieces`).

## Temporary decision

Left unfixed in task 13. The fix needs the replacement marks to travel through
`TextReply` and `ReplayPlayer._segment`, which is shared with journal replay;
that is wider than the task 13 follow-up (CLAUDE.md 0.3). The standalone path,
which task 13 delivers, is fixed. PROJECT.md "Architecture: standalone
workspace" records the gap.

## Future considerations

Reuse `segment_pieces` in the voice guide rather than a second segmentation
rule. Journal replay must keep voicing stored text as before (it has no
dictionary marks).
