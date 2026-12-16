import logging
from pathlib import Path

from jarvis.launcher.taskbar import set_taskbar_identity, taskbar_properties

APP_ID = 5
RELAUNCH_COMMAND = 2
RELAUNCH_ICON = 3
DISPLAY_NAME = 4
PYTHONW = Path("C:/Program Files/jarvis/pythonw.exe")


def properties(icon: str = "C:/home/brand/brand.ico") -> dict[int, str]:
    return dict(taskbar_properties("Work", Path(icon), PYTHONW))


def test_the_taskbar_entry_carries_the_brand_icon_name_and_launcher_command():
    entry = properties()

    assert entry[RELAUNCH_ICON] == f"{Path('C:/home/brand/brand.ico')},0"
    assert entry[DISPLAY_NAME] == "Work"
    assert entry[RELAUNCH_COMMAND] == f'"{PYTHONW}" -m jarvis.launcher'


def test_the_app_id_is_written_after_the_relaunch_properties():
    written = taskbar_properties("Work", Path("a.ico"), PYTHONW)

    assert written[-1][0] == APP_ID


def test_windows_share_a_taskbar_group_only_when_they_share_an_icon():
    assert properties()[APP_ID] == properties()[APP_ID]
    assert properties()[APP_ID] != properties("C:/other/brand/brand.ico")[APP_ID]


def test_the_app_id_is_one_the_shell_accepts():
    app_id = properties()[APP_ID]

    assert app_id.startswith("Jarvis.")
    assert " " not in app_id
    assert len(app_id) <= 128


def test_the_properties_are_written_to_the_given_window():
    writes = []

    set_taskbar_identity(
        42, "Work", Path("a.ico"), write=lambda hwnd, items: writes.append(hwnd)
    )

    assert writes == [42]


def test_a_refused_window_property_only_logs_a_warning(caplog):
    def refuse(hwnd, items) -> None:
        raise OSError("access denied")

    with caplog.at_level(logging.WARNING):
        set_taskbar_identity(42, "Work", Path("a.ico"), write=refuse)

    assert "access denied" in caplog.text
