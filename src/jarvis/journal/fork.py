from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from jarvis.journal.events import JournalEvent
from jarvis.journal.external_canvas import MCP_CANVAS_SOURCE
from jarvis.journal.gate_refusal import GATE_SOURCE
from jarvis.journal.proxy_exchange import PROXY_SOURCES
from jarvis.journal.store import JournalReplay

# Stands in for a past voice turn whose words were never transcribed. A seed
# reconstructs turns as text and carries none of their audio, so this has to
# read as a label for something that happened, never as an instruction to
# listen to a recording the request does not contain.
UNTRANSCRIBED_VOICE_TURN_TEXT = "[голосовое сообщение без расшифровки]"

# An external canvas carries role "assistant" but is another assistant's text:
# seeding it would present it to the local model as its own past turn. The
# personal proxy's records are the same case, and its heard text is personal.
# A gate marker is a note for the owner about a refused tool call, not a turn.
_EXCLUDED_SOURCES = frozenset(
    {"context", GATE_SOURCE, MCP_CANVAS_SOURCE, *PROXY_SOURCES}
)


@dataclass(frozen=True)
class ForkSeedTurn:
    role: str
    text: str


@dataclass(frozen=True)
class ForkSeedDropReport:
    dropped_turns: int
    skipped_events: int
    truncated: bool
    excluded_events: int = 0


@dataclass(frozen=True)
class ForkSeedResult:
    turns: tuple[ForkSeedTurn, ...]
    drop_report: ForkSeedDropReport


class ForkSessionReason(Enum):
    ACCEPTED = "accepted"
    BUSY = "busy"
    OVERSIZE_TURN = "oversize_turn"


@dataclass(frozen=True)
class ForkSessionResult:
    reason: ForkSessionReason
    new_session_id: str | None = None
    drop_report: ForkSeedDropReport | None = None
    provenance_text: str | None = None
    oversize_turn_chars: int | None = None
    max_chars: int | None = None

    @property
    def accepted(self) -> bool:
        return self.reason is ForkSessionReason.ACCEPTED


class ForkSeedOversizeTurnError(ValueError):
    def __init__(self, turn_chars: int, budget_chars: int) -> None:
        super().__init__("a single journal turn exceeds the fork seed character budget")
        self.turn_chars = turn_chars
        self.budget_chars = budget_chars


def build_fork_seed(replay: JournalReplay, budget_chars: int) -> ForkSeedResult:
    if budget_chars < 0:
        raise ValueError("budget_chars must not be negative")

    seedable_turns: list[ForkSeedTurn] = []
    skipped_events = 0
    excluded_events = 0
    for record in replay.records:
        event = record.event
        if _is_excluded_event(event):
            excluded_events += 1
            continue
        turn = _seed_turn(event)
        if turn is None:
            skipped_events += 1
        else:
            seedable_turns.append(turn)

    if seedable_turns:
        latest_turn_chars = len(seedable_turns[-1].text)
        if latest_turn_chars > budget_chars:
            raise ForkSeedOversizeTurnError(latest_turn_chars, budget_chars)

    selected_start = len(seedable_turns)
    selected_chars = 0
    for index in range(len(seedable_turns) - 1, -1, -1):
        turn = seedable_turns[index]
        turn_chars = len(turn.text)
        if selected_chars + turn_chars > budget_chars:
            break
        selected_start = index
        selected_chars += turn_chars

    selected = tuple(seedable_turns[selected_start:])
    dropped_turns = selected_start
    return ForkSeedResult(
        turns=selected,
        drop_report=ForkSeedDropReport(
            dropped_turns=dropped_turns,
            skipped_events=skipped_events,
            truncated=dropped_turns > 0,
            excluded_events=excluded_events,
        ),
    )


def _is_excluded_event(event: JournalEvent) -> bool:
    return event.source in _EXCLUDED_SOURCES


def _seed_turn(event: JournalEvent) -> ForkSeedTurn | None:
    text = _model_facing_text(event)
    if text == "":
        return None
    return ForkSeedTurn(role=event.role, text=text)


def _model_facing_text(event: JournalEvent) -> str:
    if event.role == "user" and event.source == "voice":
        if event.transcript is not None and event.transcript != "":
            return event.transcript
        if event.text != "":
            return event.text
        return UNTRANSCRIBED_VOICE_TURN_TEXT
    return event.text
