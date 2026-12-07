import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from jarvis.core.spoken_text import SpokenPiece, spoken_text
from jarvis.project.context import ProjectContext
from jarvis.project.pronunciation import PronunciationDictionary, PronunciationError
from jarvis.project.pronunciation_loading import load_pronunciation

module_logger = logging.getLogger(__name__)

PronunciationLoader = Callable[[Path], PronunciationDictionary]


class ProjectPronunciation:
    """A project's dictionary applied to speech, read fresh every time.

    The file is read again for every use, so an edit applies to the next reply
    or request without a restart; nothing is cached. An unusable file costs
    the dictionary, never the speech: the text is spoken as written. The voice
    guide applies it to a whole canvas (`apply`); a standalone run takes one
    rule per reply and applies it to each speech unit (`rule_for_reply`)."""

    def __init__(
        self,
        project: ProjectContext,
        loader: PronunciationLoader = load_pronunciation,
        logger: logging.Logger = module_logger,
    ) -> None:
        self._project = project
        self._loader = loader
        self._logger = logger

    async def apply(self, text: str) -> str:
        rule = await self.rule_for_reply()
        return spoken_text(rule(text))

    async def rule_for_reply(self) -> Callable[[str], list[SpokenPiece]]:
        try:
            dictionary = await asyncio.to_thread(self._loader, self._project.root)
        except PronunciationError as problem:
            self._logger.warning("Pronunciation dictionary not applied: %s", problem)
            return _unchanged
        except Exception:
            self._log_unexpected_failure()
            return _unchanged
        return lambda text: self._apply(dictionary, text)

    def _apply(
        self, dictionary: PronunciationDictionary, text: str
    ) -> list[SpokenPiece]:
        try:
            return dictionary.pieces(text)
        except Exception:
            self._log_unexpected_failure()
            return [SpokenPiece(text)]

    def _log_unexpected_failure(self) -> None:
        self._logger.exception(
            "Pronunciation dictionary of project %s failed unexpectedly",
            self._project.root,
        )


def _unchanged(text: str) -> list[SpokenPiece]:
    return [SpokenPiece(text)]
