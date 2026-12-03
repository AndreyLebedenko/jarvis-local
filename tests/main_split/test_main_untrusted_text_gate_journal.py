from datetime import UTC, datetime

from _support_from_test_main import _fake_app

from jarvis.app import unwire, wire
from jarvis.core.bus import EventBus
from jarvis.journal import JournalRecorder, JournalStore
from jarvis.tools.interception import UntrustedTurnRefusal


async def test_wire_journals_every_untrusted_turn_refusal(tmp_path):
    """Without this subscription the refusal reaches the model and the log but
    never the journal, where the owner is meant to see it."""
    bus = EventBus()
    app = _fake_app(bus=bus)
    app.journal_recorder = JournalRecorder(
        JournalStore(tmp_path),
        clock=lambda: datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC),
    )
    subscriptions = wire(app)

    await bus.publish(
        UntrustedTurnRefusal,
        UntrustedTurnRefusal(
            correlation_id="c1", blocked_tool="remember", tainting_tool="lookup"
        ),
    )
    await app.journal_recorder.wait_for_pending()

    [event] = (
        JournalStore(tmp_path).read_session(app.journal_recorder.session_id).events
    )
    assert (event.role, event.source) == ("system", "gate")
    assert event.metadata == {"blocked_tool": "remember", "tainting_tool": "lookup"}
    unwire(app, subscriptions)
