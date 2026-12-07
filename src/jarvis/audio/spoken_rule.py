"""A rewrite of the text Jarvis speaks, applied to each speech unit after the
streamed answer has been split into units.

The rule is a plain function so the audio package does not depend on where it
comes from (a project's pronunciation dictionary). It runs after the units
exist because a term may arrive split across tokens. It marks which stretches
it wrote, because a replacement may be written in another script than the term
(a Latin term spoken in Cyrillic must reach the Russian route, not the English
one) while the rest of the unit keeps the routing of the speech language.
"""

from collections.abc import Awaitable, Callable

from jarvis.audio.language_segments import segment_pieces
from jarvis.core.lifecycle import CharsetSpeechRouting, SpeechLanguage
from jarvis.core.spoken_text import SpokenPiece, spoken_text

SpokenTextRule = Callable[[str], list[SpokenPiece]]
"""Never raises: a rule that cannot be applied returns its input as one piece
that is not replaced."""

SpokenTextRuleProvider = Callable[[], Awaitable[SpokenTextRule]]
"""Called once for each reply that will be spoken, before its first token."""


def voiced_units(
    text: str,
    language: str,
    rule: SpokenTextRule | None,
    speech_language: SpeechLanguage,
) -> list[tuple[str, str]]:
    if rule is None:
        return [(text, language)]
    pieces = rule(text)
    spoken = spoken_text(pieces)
    if spoken == text:
        return [(text, language)]
    pinned_language = (
        None if isinstance(speech_language, CharsetSpeechRouting) else language
    )
    segments = segment_pieces(pieces, pinned_language)
    if segments:
        return [(segment.text, segment.language) for segment in segments]
    return [(spoken, language)]
