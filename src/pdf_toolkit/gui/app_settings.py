"""
app_settings.py
---------------
Where the app keeps its preferences: window size and position, the panel
sizes, dark mode and the Toolkit group used last.

Always use app_settings() instead of QSettings("PGSL", "PDF Toolkit").

When the PGSL_SETTINGS_FILE environment variable is set, an INI file at that
path is used instead. The test suite sets it, so running the tests never
reads, changes or wipes the real settings of the person running them (before
this, every test run cleared them: the registry on Windows, the preferences
file on macOS, ~/.config/PGSL on Linux).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QSettings

ORGANIZATION = "PGSL"
APPLICATION = "PDF Toolkit"
SETTINGS_FILE_VARIABLE = "PGSL_SETTINGS_FILE"


def app_settings() -> QSettings:
    """The app's settings (see the top of this file)."""
    path = os.environ.get(SETTINGS_FILE_VARIABLE)
    if path:
        return QSettings(path, QSettings.Format.IniFormat)
    return QSettings(ORGANIZATION, APPLICATION)
