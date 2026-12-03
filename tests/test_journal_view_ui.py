"""task-journal-05: structural checks for the static Journal view.

Same approach as tests/test_ui_qa.py: parse the UI sources as text/HTML
and assert structure, never run a browser (Testing protocol - the visual
pass is a human-run handoff).
"""

import re
from html.parser import HTMLParser

from jarvis.ui.status_console import UI_DIR

INDEX_HTML = (UI_DIR / "index.html").read_text(encoding="utf-8")
STYLE_CSS = (UI_DIR / "style.css").read_text(encoding="utf-8")
APP_JS = (UI_DIR / "app.js").read_text(encoding="utf-8")
STRINGS_JS = (UI_DIR / "strings.js").read_text(encoding="utf-8")

JOURNAL_STRING_KEYS = (
    "view_status",
    "view_journal",
    "view_settings",
    "journal_sessions_title",
    "journal_no_sessions",
    "journal_no_selection",
    "journal_empty_feed",
    "journal_hidden_placeholder",
    "journal_source_voice",
    "journal_source_text",
    "journal_source_dock",
    "journal_source_attachment",
    "journal_source_assistant",
    "journal_source_fork",
    "journal_source_context",
    "journal_source_gate",
    "journal_gate_refusal",
    "journal_search_label",
    "journal_search_placeholder",
    "journal_search_date_from",
    "journal_search_date_to",
    "journal_search_clear",
    "journal_search_no_results",
    "journal_input_placeholder",
    "journal_input_send",
    "journal_input_busy",
    "journal_input_hidden",
    "journal_input_empty",
    "journal_input_over_limit",
    "journal_input_failed",
    "journal_input_sent",
    "journal_attach",
    "journal_attach_title",
    "journal_drop_target",
    "journal_attachment_pending",
    "journal_attachment_remove",
    "journal_attachment_status_accepted",
    "journal_attachment_status_warning",
    "journal_attachment_status_rejected",
    "journal_attachment_class_audio",
    "journal_attachment_class_image",
    "journal_attachment_class_text",
    "journal_attachment_class_unknown",
    "journal_copy_answer",
    "journal_copy_done",
    "journal_copy_failed",
    "journal_image_missing",
    "journal_usage_total",
    "journal_new_context",
    "journal_new_context_confirm",
    "journal_new_context_ready",
    "journal_new_context_required",
    "journal_new_context_busy",
    "journal_new_context_hidden",
    "journal_new_context_failed",
    "journal_memory_open",
    "journal_memory_close",
    "journal_memory_title",
    "journal_memory_note",
    "journal_memory_self_title",
    "journal_memory_self_description",
    "journal_memory_memory_title",
    "journal_memory_memory_description",
    "journal_memory_save",
    "journal_memory_saved",
    "journal_memory_counter",
    "journal_memory_over_limit",
    "journal_memory_hidden",
    "journal_memory_load_failed",
    "journal_memory_save_failed",
    "journal_memory_discard_confirm",
    "journal_session_delete",
    "journal_session_continue",
    "journal_session_active",
    "journal_delete_confirm",
    "journal_delete_failed",
    "journal_delete_active",
    "journal_delete_not_found",
    "journal_fork_started",
    "journal_fork_busy",
    "journal_fork_hidden",
    "journal_fork_unknown",
    "journal_fork_oversize",
    "journal_fork_failed",
    "journal_fork_truncated",
)


class _JournalViewParser(HTMLParser):
    """Collects the element tree and text nodes of #journalView."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.texts = []  # (text, owning tag attrs) for text inside the view
        self.input_dock_depth = None
        self.input_dock_tags = []
        self.view_toggle_buttons = []
        self._attr_stack = []
        self._in_view_toggle_depth = None

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if attrs_dict.get("id") == "journalView":
            self.depth = 1
            self._attr_stack = [attrs_dict]
            return
        if self.depth:
            self.depth += 1
            self._attr_stack.append(attrs_dict)
            if attrs_dict.get("id") == "journalInputDock":
                self.input_dock_depth = self.depth
            if self.input_dock_depth:
                self.input_dock_tags.append((tag, attrs_dict))
        if attrs_dict.get("id") == "viewToggle":
            self._in_view_toggle_depth = 1
        elif self._in_view_toggle_depth:
            self._in_view_toggle_depth += 1
            if tag == "button":
                self.view_toggle_buttons.append(attrs_dict)

    def handle_endtag(self, tag):
        if self.depth:
            if self.depth == self.input_dock_depth:
                self.input_dock_depth = None
            self.depth -= 1
            self._attr_stack.pop()
        if self._in_view_toggle_depth:
            self._in_view_toggle_depth -= 1

    def handle_data(self, data):
        if self.depth and data.strip():
            self.texts.append((data.strip(), self._attr_stack[-1]))


def _parse_journal_view():
    parser = _JournalViewParser()
    parser.feed(INDEX_HTML)
    return parser


def test_header_has_status_journal_settings_switcher():
    parser = _parse_journal_view()
    views = [button.get("data-view") for button in parser.view_toggle_buttons]
    assert views == ["status", "journal", "settings"]
    for button in parser.view_toggle_buttons:
        assert "setActiveView(" in button.get("onclick", "")
        assert button.get("data-i18n") in (
            "view_status",
            "view_journal",
            "view_settings",
        )


def test_switcher_toggles_view_visibility_via_css():
    """The journal replaces the central column and is invisible by default
    (data-view="status" on <html> keeps the Status view untouched)."""
    assert 'data-view="status"' in INDEX_HTML.split("<body>")[0]
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert ".journal, .settings { display: none; }" in compact
    assert 'html[data-view="journal"] .main { display: none; }' in compact
    assert re.search(
        r'html\[data-view="journal"\] \.journal \{[^}]*display: grid;', compact
    )


def test_system_events_panel_is_hidden_in_journal_view():
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert 'html[data-view="journal"] .logpanel { display: none; }' in compact


def test_settings_tab_hosts_the_configuration_form():
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert 'id="settingsView"' in INDEX_HTML
    settings_start = INDEX_HTML.index('id="settingsView"')
    journal_start = INDEX_HTML.index('id="journalView"', settings_start)
    settings_markup = INDEX_HTML[settings_start:journal_start]
    assert 'id="configPanel"' in settings_markup
    assert 'id="modelSelect"' in settings_markup
    assert 'id="micSelect"' in settings_markup
    assert 'html[data-view="settings"] .main { display: none; }' in compact
    assert 'html[data-view="settings"] .logpanel { display: none; }' in compact
    assert re.search(
        r'html\[data-view="settings"\] \.settings \{[^}]*display: flex;',
        compact,
    )


def test_input_dock_has_textarea_and_send_action():
    parser = _parse_journal_view()
    tags = {attrs.get("id"): tag for tag, attrs in parser.input_dock_tags}
    assert tags["journalInputDock"] == "form"
    assert tags["journalTextInput"] == "textarea"
    assert tags["journalSendButton"] == "button"
    assert 'data-i18n-placeholder="journal_input_placeholder"' in INDEX_HTML
    assert 'onsubmit="submitJournalInput(); return false"' in INDEX_HTML
    assert 'onkeydown="onJournalInputKeyDown(event)"' in INDEX_HTML


def test_input_textarea_is_comfortably_tall_by_default():
    # The textarea opens multi-line instead of a one-line strip the user has to
    # drag every time; still user-resizable.
    assert 'id="journalTextInput" rows="3"' in INDEX_HTML
    rule = STYLE_CSS.split(".journal-input-dock textarea {")[1].split("}")[0]
    assert "min-height: 72px" in rule
    assert "resize: vertical" in rule


def test_input_dock_is_inactive_for_a_non_active_session():
    # Input targets the active session, so the dock is only live while the
    # selected session IS the active one; any other session hides it behind a
    # localized note and disables its controls.
    target_body = APP_JS.split("function _journalInputTargetsSelectedSession()")[
        1
    ].split("\n}")[0]
    assert "_journalActiveSessionId === null" in target_body
    assert "_journalSelectedSessionId === _journalActiveSessionId" in target_body
    assert "return _isProxyRunMode();" in target_body

    sync_body = APP_JS.split("function _syncJournalInputControls()")[1].split("\n}")[0]
    assert "!_journalInputTargetsSelectedSession()" in sync_body
    assert 'dock.classList.toggle("inactive-session"' in sync_body
    assert "input.disabled = disabled;" in sync_body

    # The dock must re-sync when the viewed or the active session changes.
    select_body = APP_JS.split("async function selectJournalSession(")[1].split("\n}")[
        0
    ]
    assert "_syncJournalInputControls();" in select_body
    usage_body = APP_JS.split("function _applyJournalUsage(")[1].split("\n}")[0]
    assert "_syncJournalInputControls();" in usage_body

    assert 'id="journalInputInactiveNote"' in INDEX_HTML
    assert 'data-i18n="journal_input_inactive_session"' in INDEX_HTML
    assert ".journal-input-dock.inactive-session" in STYLE_CSS


def test_input_dock_has_attachment_picker_and_drop_target():
    parser = _parse_journal_view()
    tags = {attrs.get("id"): tag for tag, attrs in parser.input_dock_tags}
    assert tags["journalFileInput"] == "input"
    assert tags["journalAttachButton"] == "button"
    assert tags["journalDropTarget"] == "div"
    assert tags["journalAttachmentList"] == "div"
    assert 'type="file"' in INDEX_HTML
    assert "multiple" in INDEX_HTML
    assert 'onchange="onJournalFileInputChanged(event)"' in INDEX_HTML
    assert 'onclick="openJournalFilePicker()"' in INDEX_HTML
    assert 'ondragover="onJournalAttachmentDragOver(event)"' in INDEX_HTML
    assert 'ondrop="onJournalAttachmentDrop(event)"' in INDEX_HTML
    assert 'data-i18n="journal_attach"' in INDEX_HTML
    assert 'data-i18n-title="journal_attach_title"' in INDEX_HTML
    assert 'data-i18n="journal_drop_target"' in INDEX_HTML


def test_persistent_upload_marker_is_sent_in_pending_order():
    # The persist field carries 0-based indices into the pending-file order
    # (the same order FormData appends "files"), built by skipping sent entries.
    assert 'body.append("persist", JSON.stringify(persistIndices))' in APP_JS
    body = APP_JS.split("function _journalPersistIndices()")[1].split("\n}")[0]
    assert "if (entry.sent) continue;" in body
    assert "if (entry.persist) indices.push(pendingIndex);" in body


def test_persistent_upload_has_a_per_file_toggle():
    assert "function toggleJournalAttachmentPersist(index)" in APP_JS
    assert "function _journalAttachmentPersistToggle(" in APP_JS
    assert 'uiString("journal_attachment_persist")' in APP_JS
    toggle_body = APP_JS.split("function toggleJournalAttachmentPersist(index)")[
        1
    ].split("\n}")[0]
    # A sent file can no longer be re-marked.
    assert "if (!entry || entry.sent) return;" in toggle_body


def test_persistent_save_failure_survives_the_completed_clear():
    """Regression (codex review): an accepted upload whose persistent save
    failed still has transient status 'accepted', so clearing on status alone
    would silently hide the 'Not saved' failure. The clear must keep it."""
    clear_body = APP_JS.split("function _clearCompletedJournalAttachments()")[1].split(
        "\n}"
    )[0]
    assert "_entryPersistFailed(entry)" in clear_body

    failed_body = APP_JS.split("function _entryPersistFailed(entry)")[1].split("\n}")[0]
    assert 'persistent.status === "rejected"' in failed_body


def test_persistent_save_failure_is_dismissable():
    element_body = APP_JS.split("function _journalAttachmentElement(entry, index)")[
        1
    ].split("\nfunction ")[0]
    # The remove control shows while pending OR once sent with a failed save.
    assert "if (!entry.sent || _entryPersistFailed(entry)) {" in element_body


def test_persistent_save_outcome_is_rendered_from_the_payload():
    detail_body = APP_JS.split("function _journalAttachmentPersistDetail(result)")[
        1
    ].split("\n}")[0]
    assert 'persistent.status === "saved"' in detail_body
    assert 'uiString("journal_attachment_persist_saved")' in detail_body
    assert 'uiString("journal_attachment_persist_rejected")' in detail_body


def test_hidden_placeholder_logic_present():
    """Hidden swaps the whole view for a generic placeholder: CSS does the
    swap, app.js drops fetched content and refetches on Open (defense in
    depth on top of the transport refusing content while Hidden)."""
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert (
        'html[data-visibility="hidden"] .journal-sessions, '
        'html[data-visibility="hidden"] .journal-feed-pane { display: none; }'
        in compact
    )
    assert (
        'html[data-visibility="hidden"] .journal-hidden-placeholder '
        "{ display: flex; }" in compact
    )
    assert 'id="journalHiddenPlaceholder"' in INDEX_HTML
    assert "_onJournalVisibilityChanged(payload.mode)" in APP_JS
    assert "_clearJournalContent()" in APP_JS
    assert "_clearJournalMemoryPanel();" in APP_JS
    assert "_clearJournalAttachments();" in APP_JS


def test_stale_journal_responses_cannot_repopulate_hidden_dom():
    """A sessions/feed response that resolves after Hidden wiped the DOM
    must be dropped: both fetchers capture the content generation before
    their await and bail if _clearJournalContent() bumped it (or Hidden is
    still active) - otherwise the defense-in-depth clear would only hold
    until the in-flight response landed."""
    clear_body = APP_JS.split("function _clearJournalContent()")[1].split("\n}")[0]
    assert "_journalContentGeneration += 1" in clear_body
    sessions_body = APP_JS.split("async function refreshJournalSessions(")[1].split(
        "\n}"
    )[0]
    assert "const generation = _journalContentGeneration;" in sessions_body
    assert (
        "if (generation !== _journalContentGeneration || _isHiddenActive()) return;"
        in sessions_body
    )
    # selectJournalSession must not early-return (task-journal-06: every
    # completion drives the deferred-refetch check), so its stale/Hidden
    # protection gates the render instead.
    feed_body = APP_JS.split("async function selectJournalSession(")[1].split("\n}")[0]
    assert "const generation = _journalContentGeneration;" in feed_body
    assert "generation === _journalContentGeneration && !_isHiddenActive()" in feed_body
    assert "if (valid && _journalSelectedSessionId === sessionId) {" in feed_body


def test_hidden_attribute_actually_hides_journal_placeholders():
    """The feed-pane placeholder has an author display rule, which beats
    the hidden attribute's UA display: none - without an explicit [hidden]
    override the "empty" label keeps its flex: 1 half of the column below
    the feed (observed live 2026-07-17)."""
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert ".journal-empty[hidden] { display: none; }" in compact


def test_feed_reanchors_when_a_thumbnail_load_grows_the_scroll_height():
    assert "_reanchorJournalFeedAfterGrowth(image.offsetHeight)" in APP_JS
    body = APP_JS.split("function _reanchorJournalFeedAfterGrowth(")[1].split("\n}")[0]
    assert "feed.scrollTop = feed.scrollHeight;" in body


def _string_catalog(language):
    marker = f"  {language}: {{"
    start = STRINGS_JS.index(marker)
    end = STRINGS_JS.index("\n  },", start)
    body = STRINGS_JS[start:end]
    return dict(re.findall(r'(\w+): "((?:[^"\\]|\\.)*)"', body))


def test_every_new_journal_string_exists_in_both_languages():
    english = _string_catalog("en")
    russian = _string_catalog("ru")
    for key in JOURNAL_STRING_KEYS:
        assert key in english, key
        assert key in russian, key
    assert set(english) == set(russian)


def test_journal_markup_has_no_hardcoded_visible_text():
    """Every text node inside #journalView must come from strings.js via
    data-i18n, so applyUiLanguage() re-stamps all of it."""
    parser = _parse_journal_view()
    assert parser.texts, "journal view markup not found in index.html"
    english = _string_catalog("en")
    for text, owner_attrs in parser.texts:
        key = owner_attrs.get("data-i18n")
        assert key is not None, f"hardcoded journal text: {text!r}"
        assert english[key].replace("{brand}", "Jarvis") == text


def test_journal_rendering_reads_labels_through_ui_strings():
    assert 'uiString("journal_empty_feed")' in APP_JS
    assert 'uiString("journal_no_selection")' in APP_JS
    assert '"journal_source_" + source' in APP_JS


def test_journal_continue_posts_to_the_session_fork_endpoint():
    session_body = APP_JS.split("function _journalSessionElement(")[1].split("\n}")[0]
    assert "continueJournalSession(session.id)" in session_body
    assert "session.id !== _journalActiveSessionId" in session_body
    body = APP_JS.split("async function continueJournalSession(")[1].split("\n}")[0]
    assert '"/api/journal/sessions/" + encodeURIComponent(sessionId) + "/fork"' in body
    assert 'method: "POST"' in body
    assert 'payload.status === "ok"' in body
    assert "selectJournalSession(payload.session_id);" in body


def test_journal_continue_errors_are_localized():
    body = APP_JS.split("function _journalForkErrorMessage(")[1].split("\n}")[0]
    assert 'payload.status === "hidden"' in body
    assert 'payload.reason === "busy"' in body
    assert 'payload.reason === "unknown_session"' in body
    assert 'payload.reason === "oversize_turn"' in body
    assert 'uiString("journal_fork_failed")' in body


def test_journal_new_context_is_an_explicit_journal_action():
    assert 'id="journalNewContextButton"' in INDEX_HTML
    assert 'onclick="startNewJournalContext()"' in INDEX_HTML
    assert 'data-i18n="journal_new_context"' in INDEX_HTML
    body = APP_JS.split("async function startNewJournalContext(")[1].split("\n}")[0]
    assert '"/api/journal/context/new"' in body
    assert 'method: "POST"' in body
    assert "_confirmStartNewJournalContext()" in body
    assert "_journalSelectedSessionId = payload.session_id || null;" in body
    assert "selectJournalSession(payload.session_id);" in body
    assert 'uiString("journal_new_context_ready")' in body


def test_new_context_event_body_is_localized_not_the_stored_text():
    body = APP_JS.split("function _journalEventBodyText(")[1].split("\n}")[0]
    assert 'event.source === "context"' in body
    assert 'event.metadata.kind === "new_context"' in body
    assert 'uiString("journal_new_context_event")' in body
    assert "return event.text;" in body


def test_gate_event_body_is_localized_from_its_metadata_naming_both_tools():
    body = APP_JS.split("function _journalEventBodyText(")[1].split("\n}")[0]
    assert 'event.source === "gate"' in body
    assert 'uiString("journal_gate_refusal")' in body
    assert "event.metadata.blocked_tool" in body
    assert "event.metadata.tainting_tool" in body


def test_gate_event_text_has_a_placeholder_for_each_tool_in_both_languages():
    for language in ("en", "ru"):
        text = _string_catalog(language)["journal_gate_refusal"]
        assert "{blocked}" in text
        assert "{source}" in text


def test_system_role_journal_lines_are_styled_as_visible_system_lines():
    assert '.journal-msg[data-role="system"]' in STYLE_CSS


def test_placeholder_session_titles_are_localized_by_kind():
    body = APP_JS.split("function _journalSessionTitle(")[1].split("\n}")[0]
    assert 'session.title_kind === "new_context"' in body
    assert 'uiString("journal_session_title_new_context")' in body
    assert 'session.title_kind === "voice_only"' in body
    assert 'uiString("journal_session_title_voice_only")' in body
    assert 'session.title_kind === "mcp_session"' in body
    assert 'uiString("journal_session_title_mcp_session")' in body
    assert 'session.title_kind === "proxy_session"' in body
    assert 'uiString("journal_session_title_proxy_session")' in body
    assert "return session.title;" in body


def test_every_placeholder_session_title_string_exists_in_both_languages():
    for key in (
        "journal_session_title_new_context",
        "journal_session_title_voice_only",
        "journal_session_title_mcp_session",
        "journal_session_title_proxy_session",
    ):
        assert STRINGS_JS.count(key + ":") == 2, key


def test_journal_new_context_is_not_the_fork_continue_action():
    new_context_body = APP_JS.split("async function startNewJournalContext(")[1].split(
        "\n}"
    )[0]
    continue_body = APP_JS.split("async function continueJournalSession(")[1].split(
        "\n}"
    )[0]
    assert "/api/journal/context/new" in new_context_body
    assert "/fork" not in new_context_body
    assert "/fork" in continue_body
    assert "/api/journal/context/new" not in continue_body


def test_journal_new_context_errors_are_localized_and_hidden_aware():
    body = APP_JS.split("function _journalNewContextErrorMessage(")[1].split("\n}")[0]
    assert 'payload.status === "hidden"' in body
    assert 'payload.reason === "busy"' in body
    assert 'uiString("journal_new_context_failed")' in body
    start_body = APP_JS.split("async function startNewJournalContext(")[1].split("\n}")[
        0
    ]
    assert "_isHiddenActive()" in start_body
    assert 'uiString("journal_new_context_hidden")' in start_body


def test_journal_memory_panel_is_reachable_from_journal_view():
    assert 'id="journalMemoryToggle"' in INDEX_HTML
    assert 'onclick="toggleJournalMemoryPanel()"' in INDEX_HTML
    assert 'id="journalMemoryPanel"' in INDEX_HTML
    assert 'data-i18n="journal_memory_note"' in INDEX_HTML
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert ".journal-memory-panel[hidden] { display: none; }" in compact


def test_journal_annotation_panel_is_reachable_from_journal_view():
    assert 'id="journalAnnotationToggle"' in INDEX_HTML
    assert 'onclick="toggleJournalAnnotationPanel()"' in INDEX_HTML
    assert 'id="journalAnnotationPanel"' in INDEX_HTML
    assert 'data-i18n="journal_annotation_note"' in INDEX_HTML
    assert 'id="journalAnnotationGenerateSession"' in INDEX_HTML
    assert 'onclick="generateJournalAnnotationSession()"' in INDEX_HTML
    assert 'id="journalAnnotationRangeStart"' in INDEX_HTML
    assert 'id="journalAnnotationRangeEnd"' in INDEX_HTML
    assert 'id="journalAnnotationGenerateRange"' in INDEX_HTML
    assert 'onclick="generateJournalAnnotationRange()"' in INDEX_HTML
    assert 'id="journalAnnotationList"' in INDEX_HTML
    assert 'id="journalAnnotationEmpty"' in INDEX_HTML
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert ".journal-annotation-panel[hidden] { display: none; }" in compact


def test_journal_annotation_panel_note_frames_annotations_as_derived():
    """Stop condition: the UI must not make generated annotations look
    authoritative. The panel note and every card's target/source label are
    the mechanism - assert the note string itself says so, not just that a
    string exists."""
    assert (
        "not the original conversation"
        in _string_catalog("en")["journal_annotation_note"]
    )


def test_journal_annotation_panel_reloads_on_session_switch():
    body = APP_JS.split("async function selectJournalSession(")[1].split("\n}")[0]
    assert "_reloadJournalAnnotationsIfOpen(sessionId)" in body


def test_journal_annotation_panel_is_cleared_with_journal_content():
    body = APP_JS.split("function _clearJournalContent(")[1].split("\n}")[0]
    assert "_clearJournalAnnotationPanel();" in body


def test_journal_annotation_toggle_is_hidden_aware():
    body = APP_JS.split("async function toggleJournalAnnotationPanel(")[1].split("\n}")[
        0
    ]
    assert "_isHiddenActive()" in body
    assert 'uiString("journal_annotation_hidden")' in body


def test_journal_annotation_card_exposes_target_source_and_save():
    body = APP_JS.split("function _journalAnnotationElement(")[1].split("\n}")[0]
    assert "_journalAnnotationTargetLabel(annotation.target)" in body
    assert "_journalAnnotationSourceLabel(annotation)" in body
    assert (
        "saveJournalAnnotation(annotation.target.session_id, "
        "annotation.annotation_id, refs)"
    ) in body


def test_journal_annotation_target_label_distinguishes_session_from_range():
    body = APP_JS.split("function _journalAnnotationTargetLabel(")[1].split("\n}")[0]
    assert 'uiString("journal_annotation_target_session")' in body
    assert 'uiString("journal_annotation_target_range")' in body


def test_journal_annotation_save_uses_put_and_syncs_source_badge():
    body = APP_JS.split("async function saveJournalAnnotation(")[1].split("\n}")[0]
    assert 'method: "PUT"' in body
    assert (
        "refs.source.textContent = _journalAnnotationSourceLabel(payload.annotation)"
        in body
    )


def test_journal_annotation_generate_endpoints_are_typed_and_reload_list():
    session_body = APP_JS.split("async function _generateJournalAnnotation(")[1].split(
        "\n}"
    )[0]
    assert 'method: "POST"' in session_body
    assert '_journalAnnotationUrl(sessionId, null, "generate")' in session_body
    assert "await _loadJournalAnnotations(sessionId);" in session_body
    url_body = APP_JS.split("function _journalAnnotationUrl(")[1].split("\n}")[0]
    assert '"/api/journal/annotations/"' in url_body


def test_journal_annotation_range_generate_rejects_reversed_range_client_side():
    body = APP_JS.split("function generateJournalAnnotationRange(")[1].split("\n}")[0]
    assert "start === null || end === null || start > end" in body
    assert "journal_annotation_range_invalid" in body


def test_journal_annotation_generate_completion_is_token_guarded():
    """A generate call in flight when Hidden clears the panel must not have
    its late completion clobber a newer generate call's flag/buttons/message
    - only the completion whose token still matches the current one may."""
    body = APP_JS.split("async function _generateJournalAnnotation(")[1].split("\n}")[0]
    assert "_journalAnnotationGenerateToken += 1;" in body
    assert "const token = _journalAnnotationGenerateToken;" in body
    assert "if (token !== _journalAnnotationGenerateToken) return;" in body
    assert "if (token === _journalAnnotationGenerateToken) {" in body


def test_journal_annotation_clear_invalidates_in_flight_generate_token():
    body = APP_JS.split("function _clearJournalAnnotationPanel(")[1].split("\n}")[0]
    assert "_journalAnnotationGenerateToken += 1;" in body
    assert "_journalAnnotationGenerateInFlight = false;" in body
    assert "_setJournalAnnotationGenerateButtonsDisabled(false);" in body


def test_journal_annotation_load_is_token_guarded():
    """An older overlapping load for the same session/generation (e.g. the
    panel's own open-load racing a post-generate reload) must not overwrite
    a newer load's result - only the response whose token still matches the
    current one may touch the DOM."""
    body = APP_JS.split("async function _loadJournalAnnotations(")[1].split("\n}")[0]
    assert "_journalAnnotationLoadToken += 1;" in body
    assert "const token = _journalAnnotationLoadToken;" in body
    assert "token !== _journalAnnotationLoadToken" in body


def test_journal_annotation_clear_invalidates_in_flight_load_token():
    body = APP_JS.split("function _clearJournalAnnotationPanel(")[1].split("\n}")[0]
    assert "_journalAnnotationLoadToken += 1;" in body


def test_journal_annotation_strings_present_in_both_languages():
    for key in (
        "journal_annotation_open",
        "journal_annotation_close",
        "journal_annotation_title",
        "journal_annotation_note",
        "journal_annotation_generate_session",
        "journal_annotation_generate_range",
        "journal_annotation_save",
        "journal_annotation_target_session",
        "journal_annotation_target_range",
        "journal_annotation_source_generated",
        "journal_annotation_source_edited",
        "journal_annotation_generate_unknown_range",
    ):
        assert STRINGS_JS.count(key + ":") == 2


def test_journal_consolidation_panel_is_reachable_from_journal_view():
    assert 'id="journalConsolidationToggle"' in INDEX_HTML
    assert 'onclick="toggleJournalConsolidationPanel()"' in INDEX_HTML
    assert 'id="journalConsolidationPanel"' in INDEX_HTML
    assert 'data-i18n="journal_consolidation_note"' in INDEX_HTML
    assert 'id="journalConsolidationSummary"' in INDEX_HTML
    assert 'id="journalConsolidationMediaList"' in INDEX_HTML
    assert 'id="journalConsolidationLastRun"' in INDEX_HTML
    assert 'id="journalConsolidationExecute"' in INDEX_HTML
    assert 'onclick="executeJournalConsolidation()"' in INDEX_HTML
    compact = re.sub(r"\s+", " ", STYLE_CSS)
    assert ".journal-consolidation-panel[hidden] { display: none; }" in compact


def test_journal_consolidation_execute_button_is_disabled_by_default():
    """Nothing must be executable before a plan has actually loaded and
    reported a removable file - this is the only destructive control in the
    Journal surface."""
    match = re.search(r'<button[^>]*id="journalConsolidationExecute"[^>]*>', INDEX_HTML)
    assert match is not None
    assert "disabled" in match.group(0)


def test_journal_consolidation_panel_note_explains_the_dry_run_and_gate():
    note = _string_catalog("en")["journal_consolidation_note"]
    assert "transcript" in note
    assert "never touched" in note


def test_journal_consolidation_panel_reloads_on_session_switch():
    body = APP_JS.split("async function selectJournalSession(")[1].split("\n}")[0]
    assert "_reloadJournalConsolidationIfOpen(sessionId)" in body


def test_journal_consolidation_panel_is_cleared_with_journal_content():
    body = APP_JS.split("function _clearJournalContent(")[1].split("\n}")[0]
    assert "_clearJournalConsolidationPanel();" in body


def test_journal_consolidation_toggle_is_hidden_aware():
    body = APP_JS.split("async function toggleJournalConsolidationPanel(")[1].split(
        "\n}"
    )[0]
    assert "_isHiddenActive()" in body
    assert 'uiString("journal_consolidation_hidden")' in body


def test_journal_consolidation_execute_requires_a_confirm_dialog():
    """The one destructive action in the Journal surface must not fire
    without an explicit confirmation naming how many files will be removed
    (owner decision, task v1.8.0-25: preview + confirm, not execute alone)."""
    body = APP_JS.split("async function executeJournalConsolidation(")[1].split("\n}")[
        0
    ]
    assert "window.confirm(" in body
    assert 'uiString("journal_consolidation_confirm")' in body
    assert "_journalConsolidationRemovableCount" in body


def test_journal_consolidation_execute_posts_and_reloads_the_plan():
    body = APP_JS.split("async function executeJournalConsolidation(")[1].split("\n}")[
        0
    ]
    assert 'method: "POST"' in body
    assert "/execute" in body
    assert "await _loadJournalConsolidation(sessionId);" in body


def test_journal_consolidation_execute_completion_is_token_guarded():
    """A late completion from an execute call abandoned by Hidden must not
    clobber a newer execute call's flag/buttons/message - mirrors the exact
    fix already applied to annotation generate for the same race."""
    body = APP_JS.split("async function executeJournalConsolidation(")[1].split("\n}")[
        0
    ]
    assert "_journalConsolidationExecuteToken += 1;" in body
    assert "const token = _journalConsolidationExecuteToken;" in body
    assert "if (token !== _journalConsolidationExecuteToken) return;" in body
    assert "if (token === _journalConsolidationExecuteToken) {" in body


def test_journal_consolidation_clear_invalidates_in_flight_execute_token():
    body = APP_JS.split("function _clearJournalConsolidationPanel(")[1].split("\n}")[0]
    assert "_journalConsolidationExecuteToken += 1;" in body
    assert "_journalConsolidationExecuteInFlight = false;" in body


def test_journal_consolidation_load_is_token_guarded():
    body = APP_JS.split("async function _loadJournalConsolidation(")[1].split("\n}")[0]
    assert "_journalConsolidationLoadToken += 1;" in body
    assert "const token = _journalConsolidationLoadToken;" in body
    assert "token !== _journalConsolidationLoadToken" in body


def test_journal_consolidation_clear_invalidates_in_flight_load_token():
    body = APP_JS.split("function _clearJournalConsolidationPanel(")[1].split("\n}")[0]
    assert "_journalConsolidationLoadToken += 1;" in body


def test_journal_consolidation_active_and_unknown_session_disable_execute():
    body = APP_JS.split("function _renderJournalConsolidationPlan(")[1].split("\n}")[0]
    assert '"active_session"' in body
    assert '"unknown_session"' in body
    assert body.count("_setJournalConsolidationExecuteDisabled(true);") >= 2


def test_journal_consolidation_media_item_uses_typed_action_and_reason_strings():
    body = APP_JS.split("function _journalConsolidationMediaElement(")[1].split("\n}")[
        0
    ]
    assert 'uiString("journal_consolidation_reason_" + item.reason)' in body
    assert "journal_consolidation_action_remove" in body
    assert "journal_consolidation_action_keep" in body


def test_journal_consolidation_strings_present_in_both_languages():
    for key in (
        "journal_consolidation_open",
        "journal_consolidation_close",
        "journal_consolidation_title",
        "journal_consolidation_note",
        "journal_consolidation_summary",
        "journal_consolidation_execute",
        "journal_consolidation_confirm",
        "journal_consolidation_action_remove",
        "journal_consolidation_action_keep",
        "journal_consolidation_run_completed",
        "journal_consolidation_run_partial_failure",
    ):
        assert STRINGS_JS.count(key + ":") == 2


def test_journal_memory_panel_loads_and_saves_fixed_file_ids():
    assert 'const _MEMORY_FILE_IDS = ["self", "memory"];' in APP_JS
    load_body = APP_JS.split("async function loadJournalMemoryFiles(")[1].split("\n}")[
        0
    ]
    save_body = APP_JS.split("async function saveJournalMemoryFile(")[1].split("\n}")[0]
    assert '"/api/memory/files/" + fileId' in load_body
    assert '"/api/memory/files/" + fileId' in save_body
    assert 'method: "PUT"' in save_body
    assert "JSON.stringify({ content: savedContent })" in save_body


def test_journal_memory_client_blocks_over_cap_and_preserves_text_on_rejection():
    can_save = APP_JS.split("function _journalMemoryCanSave(")[1].split("\n}")[0]
    assert "state.content.length <= state.maxChars" in can_save
    save_body = APP_JS.split("async function saveJournalMemoryFile(")[1].split("\n}")[0]
    assert "state.content.length > state.maxChars" in save_body
    assert 'payload.reason === "over_limit"' in APP_JS
    assert "savedContent: persistedContent" in save_body


def test_journal_memory_save_preserves_edits_typed_during_inflight_save():
    save_body = APP_JS.split("async function saveJournalMemoryFile(")[1].split("\n}")[0]
    assert "const savedContent = state.content;" in save_body
    assert "const latest = _journalMemoryFiles.get(fileId) || state;" in save_body
    assert (
        "content: latest.content === savedContent ? persistedContent : latest.content,"
        in save_body
    )
    assert "_refreshJournalMemoryFileState(fileId);" in save_body
    assert "_renderJournalMemoryFiles();" not in save_body


def test_journal_memory_typing_updates_existing_dom_without_rerendering_textarea():
    input_body = APP_JS.split("function onJournalMemoryInput(")[1].split("\n}")[0]
    assert "_refreshJournalMemoryFileState(fileId);" in input_body
    assert "_renderJournalMemoryFiles();" not in input_body
    refresh_body = APP_JS.split("function _refreshJournalMemoryFileState(")[1].split(
        "\n}"
    )[0]
    assert ".journal-memory-counter" in refresh_body
    assert ".journal-memory-status" in refresh_body
    assert ".journal-memory-footer button" in refresh_body
    assert "save.disabled = !_journalMemoryCanSave(state);" in refresh_body
    assert "replaceChildren" not in refresh_body


def test_journal_memory_unsaved_changes_guard_navigation_and_unload():
    assert "_confirmDiscardJournalMemoryChanges()" in APP_JS
    assert "journal_memory_discard_confirm" in APP_JS
    assert 'window.addEventListener("beforeunload"' in APP_JS
    body = APP_JS.split("function setActiveView(")[1].split("\n}")[0]
    assert 'view !== "journal"' in body
    assert "ACTIVE_VIEWS.includes(view)" in body
    assert "_confirmDiscardJournalMemoryChanges()" in body


def test_journal_fork_provenance_detail_uses_text_content():
    body = APP_JS.split("function _journalProvenanceDetail(")[1].split("\n}")[0]
    assert 'event.source !== "fork"' in body
    assert 'uiString("journal_fork_truncated")' in body
    assert "detail.textContent" in body
    assert "innerHTML" not in body


def test_feed_row_labels_an_external_answer_with_its_caller():
    """An mcp_canvas row must read as somebody else's answer: the caller rides
    in the row's source label, read from the row's own metadata, and every
    other source keeps the plain source label it always had."""
    body = APP_JS.split("function _journalMessageSourceLabel(")[1].split("\n}")[0]
    assert "_journalExternalAnswerLabel(" in body
    assert "_journalCallerName(event)" in body
    assert "_journalSourceLabel(event.source)" in body
    row = APP_JS.split("function _journalEventElement(")[1].split("\nfunction ")[0]
    assert "source.textContent = _journalMessageSourceLabel(event)" in row


def test_the_external_answer_source_is_branched_on_in_one_place_only():
    """One helper owns what an external answer looks like, so a second
    external-source branch in a rendering surface could only disagree with it.
    The detail block's own guard is the one other legitimate branch: it renders
    the speech lines, not the label."""
    label = APP_JS.split("function _journalExternalAnswerLabel(")[1].split("\n}")[0]
    assert "source !== MCP_CANVAS_SOURCE" in label
    assert "return plainLabel;" in label
    assert "_journalSourceLabel(source)" in label
    assert "`${label} - ${callerName}`" in label
    surfaces = APP_JS.split("function _journalSearchHitElement(")[1].split("\n}")[0]
    assert "MCP_CANVAS_SOURCE" not in surfaces
    assert (
        "_journalExternalAnswerLabel(" in surfaces
        and "hit.caller_name" in surfaces
        and 'uiString("journal_source_assistant")' in surfaces
    )


def test_an_unknown_journal_vocabulary_value_renders_as_is():
    """Sources and speech origins/statuses are open sets, so an unrecognized
    value must render verbatim instead of throwing."""
    body = APP_JS.split("function _journalCatalogString(")[1].split("\n}")[0]
    assert "Object.prototype.hasOwnProperty.call(catalog, key)" in body
    assert ": fallback;" in body


def test_caller_name_comes_from_the_recorded_caller_metadata():
    body = APP_JS.split("function _journalCallerName(")[1].split("\n}")[0]
    assert "event.metadata?.caller" in body
    assert "caller.name" in body


def test_external_answer_detail_names_the_origin_and_a_non_spoken_status():
    """The origin always says which text was spoken; the status line appears
    only when the speech was not `spoken`, so a spoken answer carries no
    redundant note."""
    body = APP_JS.split("function _journalExternalAnswerDetail(")[1].split("\n}")[0]
    assert "event.source !== MCP_CANVAS_SOURCE" in body
    assert "event.metadata.speech_origin" in body
    assert '"journal_external_answer_origin_"' in body
    assert "event.metadata.speech_status" in body
    assert '"journal_external_answer_status_"' in body
    assert 'status !== "spoken"' in body
    assert "innerHTML" not in body


def test_feed_row_appends_the_external_answer_detail():
    body = APP_JS.split("function _journalEventElement(")[1].split("\nfunction ")[0]
    assert "_journalExternalAnswerDetail(event)" in body


def test_search_result_labels_an_external_answer_with_its_caller():
    body = APP_JS.split("function _journalSearchHitElement(")[1].split("\n}")[0]
    assert "hit.source," in body
    assert "hit.caller_name," in body
    assert 'uiString("journal_source_assistant")' in body


def test_external_answer_strings_present_in_both_languages():
    for key in (
        "journal_source_mcp_canvas",
        "journal_external_answer_origin_derivative",
        "journal_external_answer_origin_verbatim",
        "journal_external_answer_origin_caller",
        "journal_external_answer_status_muted",
        "journal_external_answer_status_interrupted",
        "journal_external_answer_status_skipped",
        "journal_external_answer_status_failed",
    ):
        assert STRINGS_JS.count(key + ":") == 2


def test_journal_spoken_derivative_detail_is_collapsed_by_default():
    """story-v1.9.0 task 3: mode 3's spoken derivative renders as a
    collapsed, expandable block under the reply - a native <details>
    element gives that with no click-handler bookkeeping of its own, and
    is collapsed by default (no `open` attribute set)."""
    body = APP_JS.split("function _journalSpokenDerivativeDetail(")[1].split("\n}")[0]
    assert 'event.role !== "assistant"' in body
    assert "event.metadata.spoken_derivative" in body
    assert 'document.createElement("details")' in body
    assert ".open = true" not in body
    assert 'uiString("journal_spoken_derivative_label")' in body
    # summary/text nodes use textContent, not detail itself
    assert "detail.textContent" not in body
    assert "text.textContent = event.metadata.spoken_derivative" in body
    assert "innerHTML" not in body


def test_journal_event_element_appends_the_spoken_derivative_detail():
    body = APP_JS.split("function _journalEventElement(")[1].split("\nfunction ")[0]
    assert "_journalSpokenDerivativeDetail(event)" in body


def test_journal_spoken_derivative_detail_treats_empty_text_as_present():
    """A legitimately recorded empty spoken_derivative ("" - e.g. the model
    produced no derivative text) must still render the block: JournalRecorder
    writes the key whenever spoken_derivative is not None, including "", so
    the guard here must check presence, not truthiness - a falsy check on
    "" would hide it exactly like a missing key would."""
    body = APP_JS.split("function _journalSpokenDerivativeDetail(")[1].split("\n}")[0]
    assert "event.metadata.spoken_derivative === undefined" in body
    assert "!event.metadata.spoken_derivative" not in body


def test_journal_spoken_derivative_detail_notes_an_interrupted_pass():
    """A derivative pass cut short by the interrupt hotkey is journaled
    with spoken_derivative_interrupted=True alongside the (possibly
    partial) spoken_derivative text - rendered as an extra note inside the
    same collapsed block, not a separate top-level outcome banner (the
    canonical reply itself is complete)."""
    body = APP_JS.split("function _journalSpokenDerivativeDetail(")[1].split("\n}")[0]
    assert "event.metadata.spoken_derivative_interrupted" in body
    assert 'uiString("journal_spoken_derivative_interrupted")' in body
    assert "note.textContent" in body
    assert "innerHTML" not in body


def test_journal_spoken_derivative_detail_notes_a_truncated_pass():
    """task-generation-num-predict-cap.md: a derivative pass cut at its own
    length cap is journaled with spoken_derivative_truncated=True and
    renders as a note inside the same collapsed block, like an interrupted
    one - the canonical reply itself is complete."""
    body = APP_JS.split("function _journalSpokenDerivativeDetail(")[1].split("\n}")[0]
    assert "event.metadata.spoken_derivative_truncated" in body
    assert 'uiString("journal_spoken_derivative_truncated")' in body


def test_journal_view_has_no_context_menu():
    """Copy is explicit button plus normal text selection; no custom
    context menu is introduced."""
    assert "contextmenu" not in APP_JS


def test_journal_input_posts_json_and_preserves_text_on_rejection():
    body = APP_JS.split("async function submitJournalInput(")[1].split("\n}")[0]
    assert '_journalUrl("/api/journal/input")' in body
    assert 'method: "POST"' in body
    assert "JSON.stringify({ text })" in body
    assert 'if (input.value === text) input.value = "";' in body
    assert 'payload.status === "accepted"' in body
    assert "journal_input_busy" in APP_JS
    assert "journal_input_over_limit" in APP_JS


def test_journal_input_submits_text_and_files_as_multipart_form_data():
    body = APP_JS.split("async function submitJournalInput(")[1].split("\n}")[0]
    assert "_journalPendingAttachmentFiles()" in body
    assert "new FormData()" in body
    assert 'body.append("text", text);' in body
    assert 'body.append("files", file, file.name);' in body
    assert "JSON.stringify({ text })" in body
    assert "pendingFiles.length > 0" in body


def test_journal_attachment_selection_renders_remove_controls():
    add_body = APP_JS.split("function _addJournalAttachmentFiles(")[1].split("\n}")[0]
    assert "_journalAttachmentEntries.push" in add_body
    assert "_renderJournalAttachments();" in add_body
    row_body = APP_JS.split("function _journalAttachmentElement(")[1].split("\n}")[0]
    assert "journal-attachment-remove" in row_body
    assert "removeJournalAttachment(index)" in row_body
    assert 'uiString("journal_attachment_remove")' in row_body
    assert "_formatJournalBytes(entry.file.size)" in row_body


def test_journal_attachment_api_results_render_per_file_statuses():
    render_body = APP_JS.split("function _renderJournalAttachments(")[1].split("\n}")[0]
    assert "_journalAttachmentElement(entry, index)" in render_body
    result_body = APP_JS.split("function _applyJournalAttachmentResults(")[1].split(
        "\n}"
    )[0]
    assert "entry.result" in result_body
    assert "payload.files" in result_body
    row_body = APP_JS.split("function _journalAttachmentElement(")[1].split("\n}")[0]
    assert '"journal_attachment_status_" + result.status' in row_body
    assert "_journalAttachmentDetail(result)" in row_body
    detail_body = APP_JS.split("function _journalAttachmentDetail(")[1].split("\n}")[0]
    assert "result.reason" in detail_body
    assert "result.warnings" in detail_body


def test_document_level_file_drop_guard_blocks_browser_file_navigation():
    assert "installJournalDocumentDropGuard();" in APP_JS
    install_body = APP_JS.split("function installJournalDocumentDropGuard(")[1].split(
        "\n}"
    )[0]
    assert (
        'document.addEventListener("dragover", _guardJournalDocumentDrop);'
        in install_body
    )
    assert (
        'document.addEventListener("drop", _guardJournalDocumentDrop);' in install_body
    )
    guard_body = APP_JS.split("function _guardJournalDocumentDrop(")[1].split(
        "function _addJournalAttachmentFiles("
    )[0]
    assert 'includes("Files")' in guard_body
    assert "event.preventDefault();" in guard_body
    assert "event.stopPropagation();" in guard_body
    assert 'target.closest("#journalDropTarget")' in guard_body
    assert "!_isHiddenActive()" in guard_body


def test_drop_zone_stops_propagation_after_handling_files():
    over_body = APP_JS.split("function onJournalAttachmentDragOver(")[1].split(
        "function onJournalAttachmentDragLeave("
    )[0]
    drop_body = APP_JS.split("function onJournalAttachmentDrop(")[1].split(
        "function installJournalDocumentDropGuard("
    )[0]
    assert "event.preventDefault();" in over_body
    assert "event.stopPropagation();" in over_body
    assert "event.preventDefault();" in drop_body
    assert "event.stopPropagation();" in drop_body


def test_empty_file_result_payload_keeps_pending_files_removable():
    """A request-size rejection returns files: [] because the transport
    aborts before per-file planning. The UI must leave selected files as
    pending so the user can remove one and retry."""
    result_body = APP_JS.split("function _applyJournalAttachmentResults(")[1].split(
        "\n}"
    )[0]
    assert "if (files.length === 0) return;" in result_body
    assert result_body.index("if (files.length === 0) return;") < result_body.index(
        "_journalAttachmentEntries = _journalAttachmentEntries.map"
    )


def test_rejected_file_result_keeps_row_removable():
    result_body = APP_JS.split("function _applyJournalAttachmentResults(")[1].split(
        "\n}"
    )[0]
    assert 'files[index].status !== "rejected"' in result_body
    row_body = APP_JS.split("function _journalAttachmentElement(")[1].split("\n}")[0]
    assert "if (!entry.sent) {" in row_body


def test_successful_attachment_submit_clears_completed_file_rows():
    submit_body = APP_JS.split("async function submitJournalInput(")[1].split("\n}")[0]
    assert "_clearCompletedJournalAttachments();" in submit_body
    assert submit_body.index(
        "_clearCompletedJournalAttachments();"
    ) > submit_body.index('payload.status === "accepted"')

    clear_body = APP_JS.split("function _clearCompletedJournalAttachments(")[1].split(
        "\n}"
    )[0]
    assert 'entry.result.status === "rejected"' in clear_body
    assert "_renderJournalAttachments();" in clear_body


def test_journal_hidden_clears_pending_attachments_and_blocks_file_submit():
    clear_body = APP_JS.split("function _clearJournalAttachments(")[1].split("\n}")[0]
    assert "_journalAttachmentEntries = [];" in clear_body
    assert 'fileInput.value = "";' in clear_body
    submit_body = APP_JS.split("async function submitJournalInput(")[1].split("\n}")[0]
    assert (
        "_clearJournalAttachments();"
        in submit_body.split('payload.status === "hidden"')[1]
    )
    attach_body = APP_JS.split("function openJournalFilePicker(")[1].split("\n}")[0]
    assert "_isHiddenActive()" in attach_body
    assert 'uiString("journal_input_hidden")' in attach_body


def test_attachment_journal_events_select_the_new_session_like_dock_events():
    helper = APP_JS.split("function _shouldSelectJournalInputSession(")[1].split("\n}")[
        0
    ]
    assert 'payload.source === "dock"' in helper
    assert 'payload.source === "attachment"' in helper


def test_journal_input_requires_an_explicit_active_context():
    body = APP_JS.split("async function submitJournalInput(")[1].split("\n}")[0]
    assert "_journalActiveSessionId === null" in body
    assert 'uiString("journal_new_context_required")' in body


def test_journal_input_enter_and_shift_enter_contract_is_present():
    body = APP_JS.split("function onJournalInputKeyDown(")[1].split("\n}")[0]
    assert 'event.key !== "Enter" || event.shiftKey' in body
    assert "event.preventDefault();" in body
    assert "submitJournalInput();" in body


def test_search_controls_use_localized_query_and_date_fields():
    assert 'id="journalSearchQuery"' in INDEX_HTML
    assert 'id="journalSearchDateFrom"' in INDEX_HTML
    assert 'id="journalSearchDateTo"' in INDEX_HTML
    assert 'data-i18n-placeholder="journal_search_placeholder"' in INDEX_HTML
    assert 'data-i18n="journal_search_clear"' in INDEX_HTML
    assert "[data-i18n-placeholder]" in STRINGS_JS


def test_search_passes_query_and_optional_date_parameters_to_transport():
    body = APP_JS.split("async function _runJournalSearch(")[1].split("\n}")[0]
    assert 'parameters.set("query", criteria.query);' in body
    assert 'parameters.set("date_from", criteria.dateFrom);' in body
    assert 'parameters.set("date_to", criteria.dateTo);' in body
    assert '"/api/journal/search?" + parameters.toString()' in body


def test_search_snippet_highlighting_uses_text_nodes_not_html_injection():
    body = APP_JS.split("function _appendHighlightedJournalSnippet(")[1].split("\n}")[0]
    assert "document.createTextNode(part)" in body
    assert "mark.textContent = match[1];" in body
    assert "innerHTML" not in body


def test_date_only_search_renders_the_raw_snippet_as_plain_text():
    search_body = APP_JS.split("async function _runJournalSearch(")[1].split("\n}")[0]
    expected_render = (
        "_renderJournalSearchResults(\n"
        "    payload ? payload.hits : [],\n"
        "    payload ? payload.locator_hits : [],\n"
        '    criteria.query !== "");'
    )
    assert expected_render in search_body
    hit_body = APP_JS.split("function _journalSearchHitElement(")[1].split("\n}")[0]
    assert "if (highlightMatches)" in hit_body
    assert "snippet.textContent = hit.snippet;" in hit_body


def test_search_hit_jumps_to_the_linked_session_turn_and_highlights_it():
    jump_body = APP_JS.split("function _jumpToJournalSearchHit(")[1].split("\n}")[0]
    assert "selectJournalSession(hit.session_id, hit.event_position);" in jump_body
    event_body = APP_JS.split("function _journalEventElement(")[1].split("\n}")[0]
    assert "message.dataset.eventPosition = String(position);" in event_body
    highlight_body = APP_JS.split("function _highlightJournalContextEvent(")[1].split(
        "\n}"
    )[0]
    assert "scrollIntoView" in highlight_body
    assert '"journal-context-hit"' in highlight_body


def test_clearing_search_restores_the_previously_selected_session():
    body = APP_JS.split("function clearJournalSearch(")[1].split("\n}")[0]
    assert "selectJournalSession(_journalSelectedSessionId);" in body
    assert "refreshJournalSessions();" in body
    assert "_clearJournalSearchControls();" in body


def test_clearing_search_without_a_selected_session_replaces_stale_results():
    clear_body = APP_JS.split("function clearJournalSearch(")[1].split("\n}")[0]
    assert "_showJournalNoSelection();" in clear_body
    empty_body = APP_JS.split("function _showJournalNoSelection(")[1].split("\n}")[0]
    assert 'document.getElementById("journalFeed").replaceChildren();' in empty_body
    assert 'uiString("journal_no_selection")' in empty_body


def test_selecting_a_session_while_searching_clears_the_stale_filter_controls():
    body = APP_JS.split("async function selectJournalSession(")[1].split("\n}")[0]
    assert "if (_isJournalSearchActive()) {" in body
    assert "_deactivateJournalSearch();" in body
    assert "_clearJournalSearchControls();" in body


def test_search_input_is_debounced_and_no_results_text_is_localized():
    body = APP_JS.split("function _scheduleJournalSearch(")[1].split("\n}")[0]
    assert "window.setTimeout" in body
    assert "}, 250);" in body
    render_body = APP_JS.split("function _renderJournalSearchResults(")[1].split("\n}")[
        0
    ]
    assert 'uiString("journal_search_no_results")' in render_body


def test_transcript_panel_only_attaches_to_positioned_voice_events():
    body = APP_JS.split("function _journalEventElement(")[1].split("\n}")[0]
    assert "position !== null && _journalEventHasAudio(event)" in body
    assert "_journalTranscriptPanel(event, position)" in body
    has_audio = APP_JS.split("function _journalEventHasAudio(")[1].split("\n}")[0]
    assert '.endsWith(".wav")' in has_audio


def test_transcript_panel_exposes_generate_and_save_controls():
    panel = APP_JS.split("function _journalTranscriptPanel(")[1].split("\n}")[0]
    assert "textarea.rows = 5;" in panel
    assert 'uiString("journal_transcript_generate")' in panel
    assert 'uiString("journal_transcript_save")' in panel
    assert "generateJournalTranscript(event.session_id, position, refs)" in panel
    assert "saveJournalTranscript(event.session_id, position, refs)" in panel
    assert "_loadJournalTranscript(event.session_id, position, refs)" in panel


def test_transcript_endpoints_are_token_scoped_and_typed():
    url_body = APP_JS.split("function _journalTranscriptUrl(")[1].split("\n}")[0]
    assert "_journalUrl(" in url_body
    assert '"/api/journal/transcripts/"' in url_body
    save_body = APP_JS.split("async function saveJournalTranscript(")[1].split("\n}")[0]
    assert 'method: "PUT"' in save_body
    generate_body = APP_JS.split("async function generateJournalTranscript(")[1].split(
        "\n}"
    )[0]
    assert 'method: "POST"' in generate_body


def test_transcript_strings_present_in_both_languages():
    for key in (
        "journal_transcript_title",
        "journal_transcript_generate",
        "journal_transcript_save",
        "journal_transcript_none",
        "journal_transcript_generating",
    ):
        assert STRINGS_JS.count(key + ":") == 2


def test_session_menu_has_show_info_entry():
    body = APP_JS.split("function _journalSessionMenuEntries(")[1].split("\n}")[0]
    assert 'uiString("journal_session_info")' in body
    assert "openSessionInfoOverlay(sessionId)" in body


def test_session_info_overlay_markup_present():
    head = INDEX_HTML.split('id="sessionInfoOverlay"')[1].split(">")[0]
    assert 'role="dialog"' in head
    assert 'aria-modal="true"' in head
    for element_id in (
        "sessionInfoName",
        "sessionInfoCreated",
        "sessionInfoSize",
        "sessionInfoFolder",
    ):
        assert f'id="{element_id}"' in INDEX_HTML
    assert 'onclick="closeSessionInfoOverlay()"' in INDEX_HTML
    assert 'onclick="copySessionInfoFolder()"' in INDEX_HTML


def test_session_info_overlay_populates_from_session_and_usage():
    body = APP_JS.split("function openSessionInfoOverlay(")[1].split("\n}")[0]
    assert "_journalSessionTitle(session)" in body
    assert "_formatJournalDate(session.start_timestamp)" in body
    assert "_formatJournalTime(session.start_timestamp)" in body
    assert "_journalUsageBySession.get(session.id)" in body
    assert "session.folder_path" in body
    # Reuses the shared inert focus trap, like the shortcuts overlay.
    assert "_setBackgroundInert(true, overlay)" in body


def test_session_info_folder_copies_via_journal_clipboard_helper():
    body = APP_JS.split("function copySessionInfoFolder(")[1].split("\n}")[0]
    assert "_copyToClipboardWithJournalStatus(path)" in body


def test_session_info_overlay_is_escapable_and_restores_background():
    assert 'document.getElementById("sessionInfoOverlay")?.hidden === false' in APP_JS
    close_body = APP_JS.split("function closeSessionInfoOverlay(")[1].split("\n}")[0]
    assert "overlay.hidden = true;" in close_body
    assert "_setBackgroundInert(false, overlay)" in close_body


def test_session_info_strings_present_in_both_languages():
    for key in (
        "journal_session_info",
        "journal_session_info_title",
        "journal_session_info_name",
        "journal_session_info_created",
        "journal_session_info_size",
        "journal_session_info_folder",
        "journal_session_info_copy_path",
    ):
        assert STRINGS_JS.count(key + ":") == 2
