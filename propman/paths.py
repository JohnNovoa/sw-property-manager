import os
import sys
from pathlib import Path


def get_base_dir():
    """Folder of the .exe when frozen, otherwise the repository root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def get_resource_dir():
    """Folder of files bundled with the program (PyInstaller's temp folder when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def get_desktop_dir():
    """Real desktop folder of the current user (honours OneDrive redirection)."""
    if sys.platform == "win32":
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)
        csidl_desktopdirectory = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl_desktopdirectory, None, 0, buffer) == 0:
            return buffer.value
    return os.path.join(os.path.expanduser("~"), "Desktop")


def resolve_path(raw, relative_to=None):
    """
    Expands a path written in the config file.

    Supports the {DESKTOP} placeholder, environment variables (%USERPROFILE%,
    $HOME) and ~. Relative paths are resolved against `relative_to`.
    Returns None for empty values.
    """
    if raw is None:
        return None

    text = str(raw).strip()
    if not text:
        return None

    if "{DESKTOP}" in text:
        text = text.replace("{DESKTOP}", get_desktop_dir())

    path = Path(os.path.expanduser(os.path.expandvars(text)))

    if not path.is_absolute() and relative_to is not None:
        path = Path(relative_to) / path

    return path
