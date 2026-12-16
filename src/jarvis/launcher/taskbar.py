"""Gives a window its own Windows taskbar entry with the brand icon.

Stdlib-only and engine-free. The entry is cosmetic: a refusal is logged and
the window keeps the default one.
"""

import ctypes
import hashlib
import logging
import sys
import uuid
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import ClassVar

from jarvis.launcher.startup import startup_command

logger = logging.getLogger(__name__)

_RELAUNCH_COMMAND = 2
_RELAUNCH_ICON = 3
_RELAUNCH_NAME = 4
_APP_ID = 5
_APP_MODEL_FORMAT = "9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"
_IID_PROPERTY_STORE = "886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"
_VT_LPWSTR = 31
_RELEASE_SLOT = 2
_SET_VALUE_SLOT = 6

Properties = tuple[tuple[int, str], ...]


class _Guid(ctypes.Structure):
    _fields_: ClassVar = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def parse(cls, text: str) -> "_Guid":
        return cls((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _PropertyKey(ctypes.Structure):
    _fields_: ClassVar = [("format", _Guid), ("pid", wintypes.DWORD)]


class _PropVariant(ctypes.Structure):
    _fields_: ClassVar = [
        ("vt", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort * 3),
        ("text", ctypes.c_wchar_p),
        ("padding", ctypes.c_void_p),
    ]


def taskbar_properties(name: str, icon: Path, pythonw: Path) -> Properties:
    digest = hashlib.sha256(str(icon).casefold().encode()).hexdigest()[:16]
    # The shell reads the relaunch values when the app id arrives: it goes last.
    return (
        (_RELAUNCH_ICON, f"{icon},0"),
        (_RELAUNCH_COMMAND, startup_command(pythonw)),
        (_RELAUNCH_NAME, name),
        (_APP_ID, f"Jarvis.{digest}"),
    )


def _write_window_properties(hwnd: int, properties: Properties) -> None:
    get_store = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    get_store.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p]
    get_store.restype = ctypes.HRESULT
    iid = _Guid.parse(_IID_PROPERTY_STORE)
    store = ctypes.c_void_p()
    get_store(hwnd, ctypes.byref(iid), ctypes.byref(store))
    vtable = ctypes.cast(
        ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
        ctypes.POINTER(ctypes.c_void_p),
    )
    release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtable[_RELEASE_SLOT])
    set_value = ctypes.WINFUNCTYPE(
        ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
    )(vtable[_SET_VALUE_SLOT])
    try:
        for pid, text in properties:
            key = _PropertyKey(_Guid.parse(_APP_MODEL_FORMAT), pid)
            value = _PropVariant(vt=_VT_LPWSTR, text=text)
            set_value(store, ctypes.byref(key), ctypes.byref(value))
    finally:
        release(store)


def set_taskbar_identity(
    hwnd: int,
    name: str,
    icon: Path,
    *,
    write: Callable[[int, Properties], None] = _write_window_properties,
) -> None:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    try:
        write(hwnd, taskbar_properties(name, icon, pythonw))
    except OSError as error:
        logger.warning("The window keeps the default taskbar entry: %s", error)
