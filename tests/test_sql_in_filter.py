from jarvis.journal.sql_in_filter import (
    JSON_ARRAY_THRESHOLD,
    append_in_filter,
    in_filter_parameters,
)


def _values(count: int) -> tuple[str, ...]:
    return tuple(f"session-{index}" for index in range(count))


def test_a_short_list_binds_one_placeholder_per_value():
    where_parts: list[str] = []

    append_in_filter(where_parts, "session_id", _values(3))

    assert where_parts == ["session_id IN (?, ?, ?)"]
    assert in_filter_parameters(_values(3)) == list(_values(3))


def test_a_list_at_the_threshold_still_binds_one_placeholder_per_value():
    values = _values(JSON_ARRAY_THRESHOLD)
    where_parts: list[str] = []

    append_in_filter(where_parts, "session_id", values)

    assert where_parts == [f"session_id IN ({', '.join('?' * len(values))})"]
    assert in_filter_parameters(values) == list(values)


def test_a_list_over_the_threshold_binds_a_single_json_array():
    values = _values(JSON_ARRAY_THRESHOLD + 1)
    where_parts: list[str] = []

    append_in_filter(where_parts, "session_id", values)

    assert where_parts == ["session_id IN (SELECT value FROM json_each(?))"]
    [bound] = in_filter_parameters(values)
    assert bound.startswith('["session-0", "session-1"')


def test_an_empty_list_adds_no_filter_and_binds_nothing():
    where_parts: list[str] = []

    append_in_filter(where_parts, "session_id", ())

    assert where_parts == []
    assert in_filter_parameters(()) == []
