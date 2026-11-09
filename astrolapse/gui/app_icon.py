"""Application icon and Windows taskbar identity.

Put the icon at astrolapse/resources/app.ico (preferred on Windows: contains
16-256 px sizes) or astrolapse/resources/app.png (square, ideally 512 px or
more). Without either file Qt's default icon is used.
"""
import logging
import os
from pathlib import Path
import sys

from PySide6.QtGui import QIcon

APP_USER_MODEL_ID = "AstroLapse.TimelapseEditor"
log = logging.getLogger(__name__)


def resources_dir():
    # PyInstaller onedir bundles data next to the extracted package.
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "astrolapse" / "resources"


def icon_path():
    for name in ("app.ico", "app.png"):
        path = resources_dir() / name
        if path.is_file():
            return path
    return None


def set_windows_app_id():
    """Give the process its own taskbar identity so Windows shows our icon,
    not python.exe's, and groups AstroLapse windows separately."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        log.warning("Could not set the Windows AppUserModelID", exc_info=True)


def apply_app_icon(app):
    path = icon_path()
    if path is None:
        return False
    icon = QIcon(str(path))
    if icon.isNull():
        log.warning("Icon file could not be loaded: %s", path)
        return False
    app.setWindowIcon(icon)
    return True
