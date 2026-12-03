"""A rewrite of the text Jarvis speaks, applied to each speech unit after the
streamed answer has been split into units.

The rule is a plain function so the audio package does not depend on where it
comes from (a project's pronunciation dictionary). It runs after the units
exist because a term may arrive split across tokens; a unit it changes is
split by script again, because the replacement may be written in another
script than the term (a Latin term spoken in Cyrillic must reach the Russian
route, not the English one).
"""

from collections.abc import Awaitable, Callable

from jarvis.audio.language_segments import segment_by_charset
from jarvis.core.lifecycle import CharsetSpeechRouting, SpeechLanguage

SpokenTextRule = Callable[[str], str]
"""Never raises: a rule that cannot be applied returns its input."""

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
    spoken = rule(text)
    if spoken == text:
        return [(text, language)]
    if isinstance(speech_language, CharsetSpeechRouting):
        segments = segment_by_charset(spoken)
        if segments:
            return [(segment.text, segment.language) for segment in segments]
    return [(spoken, language)]
