"""Windows Shell thumbnails of SOLIDWORKS files (no SOLIDWORKS needed)."""

from pathlib import Path
import ctypes
import hashlib
import shutil
import tempfile
from ctypes import wintypes
import time
import uuid

import pythoncom
import win32gui
import win32ui
from PIL import Image


# IShellItemImageFactory flags
SIIGBF_RESIZETOFIT = 0x00000000
SIIGBF_BIGGERSIZEOK = 0x00000001
SIIGBF_MEMORYONLY = 0x00000002
SIIGBF_ICONONLY = 0x00000004
SIIGBF_THUMBNAILONLY = 0x00000008
SIIGBF_INCACHEONLY = 0x00000010


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


class SIZE(ctypes.Structure):
    _fields_ = [
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
    ]


def make_guid(guid_string: str) -> GUID:
    guid = uuid.UUID(guid_string)

    data4 = (wintypes.BYTE * 8).from_buffer_copy(guid.bytes[8:])

    return GUID(
        guid.time_low,
        guid.time_mid,
        guid.time_hi_version,
        data4
    )


IID_IShellItemImageFactory = make_guid("BCC18B79-BA16-442F-80C4-8A59C30C463B")


def get_hbitmap_value(hbitmap) -> int:
    """
    Converts different ctypes HBITMAP representations into a plain integer handle.
    """

    if hasattr(hbitmap, "value"):
        return int(hbitmap.value)

    return int(hbitmap)


def hbitmap_to_pil_image(hbitmap) -> Image.Image:
    """
    Converts a Windows HBITMAP into a PIL Image.
    """

    hbitmap_handle = get_hbitmap_value(hbitmap)

    if not hbitmap_handle:
        raise RuntimeError("Invalid HBITMAP handle.")

    bitmap = win32ui.CreateBitmapFromHandle(hbitmap_handle)
    bitmap_info = bitmap.GetInfo()
    bitmap_bits = bitmap.GetBitmapBits(True)

    width = bitmap_info["bmWidth"]
    height = bitmap_info["bmHeight"]
    bits_per_pixel = bitmap_info["bmBitsPixel"]

    if bits_per_pixel == 32:
        image = Image.frombuffer(
            "RGBA",
            (width, height),
            bitmap_bits,
            "raw",
            "BGRA",
            0,
            1
        )
    else:
        image = Image.frombuffer(
            "RGB",
            (width, height),
            bitmap_bits,
            "raw",
            "BGR",
            0,
            1
        )

    image = image.copy()

    try:
        win32gui.DeleteObject(hbitmap_handle)
    except Exception:
        pass

    return image


def release_com_interface(interface_pointer) -> None:
    """
    Releases an IUnknown-derived COM interface obtained manually through
    ctypes (Release is always vtable slot 2). Without this, every preview
    request leaks a live reference to the shell item, which over a long
    session can make later thumbnail requests silently fail.
    """

    try:
        vtable = ctypes.cast(
            interface_pointer,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents

        release = ctypes.WINFUNCTYPE(
            ctypes.c_ulong,
            ctypes.c_void_p
        )(vtable[2])

        release(interface_pointer)
    except Exception:
        pass


def request_shell_thumbnail(factory_pointer, get_image, size: int, flags: int) -> wintypes.HBITMAP:
    requested_size = SIZE(size, size)
    hbitmap = wintypes.HBITMAP()

    try:
        hr = get_image(
            factory_pointer,
            requested_size,
            flags,
            ctypes.byref(hbitmap)
        )
    except OSError as error:
        # ctypes.HRESULT as a restype makes ctypes raise an OSError for any
        # non-success HRESULT instead of just returning it. A failing
        # attempt here (e.g. no cached thumbnail yet) is expected and must
        # not abort the whole preview: fall through to the next attempt.
        hr = error.winerror if error.winerror is not None else -1

    return hr, hbitmap


class WindowsThumbnailError(RuntimeError):
    """
    Raised when Windows cannot provide a real, per-file thumbnail. The
    message says why, so the caller can log it and fall back to rendering
    the preview through SOLIDWORKS.
    """


def format_hresult(hr: int) -> str:
    return f"0x{hr & 0xFFFFFFFF:08X}"


# Thumbnail fingerprint -> first file that returned it. Two different files
# returning the exact same pixels almost always means the shell handed back
# the generic SOLIDWORKS file-type icon instead of a real thumbnail.
_seen_thumbnails = {}


def get_image_fingerprint(image: Image.Image) -> str:
    return hashlib.md5(image.tobytes()).hexdigest()


def get_windows_thumbnail(
    file_path: str,
    size: int = 320,
    identity_path: str | None = None
) -> Image.Image:
    """
    Gets the real thumbnail stored for a file through the Windows Shell
    thumbnail provider. This does not open SOLIDWORKS.

    Only SIIGBF_THUMBNAILONLY is requested: without it, when the real
    thumbnail can't be extracted (e.g. files inside a SOLIDWORKS PDM vault
    view, HRESULT 0x8004B200), the shell silently falls back to the generic
    file-type icon and every file looks the same. With it, that case fails
    with an error instead, which is what lets the caller detect it.

    identity_path is the file the thumbnail belongs to, for the generic-icon
    check, when file_path is only a temporary copy of it.

    Raises WindowsThumbnailError with the reason when no real thumbnail is
    available.
    """

    path = Path(file_path).resolve()

    if not path.exists():
        raise WindowsThumbnailError(f"File not found: {file_path}")

    pythoncom.CoInitialize()

    shell32 = ctypes.windll.shell32

    factory_pointer = ctypes.c_void_p()

    hr = shell32.SHCreateItemFromParsingName(
        str(path),
        None,
        ctypes.byref(IID_IShellItemImageFactory),
        ctypes.byref(factory_pointer)
    )

    if hr != 0 or not factory_pointer.value:
        raise WindowsThumbnailError(
            f"Could not create shell item (HRESULT {format_hresult(hr)})"
        )

    try:
        vtable = ctypes.cast(
            factory_pointer,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents

        get_image = ctypes.WINFUNCTYPE(
            ctypes.HRESULT,
            ctypes.c_void_p,
            SIZE,
            ctypes.c_int,
            ctypes.POINTER(wintypes.HBITMAP)
        )(vtable[3])

        flags = SIIGBF_THUMBNAILONLY | SIIGBF_BIGGERSIZEOK

        # Second attempt after a short pause, in case the handler was
        # momentarily busy (e.g. the file was just saved).
        hr, hbitmap = request_shell_thumbnail(factory_pointer, get_image, size, flags)

        if hr != 0 or not get_hbitmap_value(hbitmap):
            time.sleep(0.15)
            hr, hbitmap = request_shell_thumbnail(factory_pointer, get_image, size, flags)

        if hr != 0 or not get_hbitmap_value(hbitmap):
            raise WindowsThumbnailError(
                f"No real thumbnail available (HRESULT {format_hresult(hr)})"
            )

        image = hbitmap_to_pil_image(hbitmap)

    finally:
        release_com_interface(factory_pointer)

    resolved_path = str(Path(identity_path or path).resolve()).lower()
    fingerprint = get_image_fingerprint(image)
    first_path = _seen_thumbnails.setdefault(fingerprint, resolved_path)

    if first_path != resolved_path:
        raise WindowsThumbnailError(
            f"Thumbnail identical to {Path(first_path).name} "
            f"(likely the generic file icon)"
        )

    return image


TEMP_COPY_PREFIX = "sw_property_manager_thumb_"


def cleanup_leftover_temp_copies() -> None:
    """
    Removes temp copies left behind by a previous session. Normally each
    copy is deleted right after its thumbnail is read, but a copy can
    survive if the thumbnail handler still had it locked at that moment or
    the app was closed mid-preview.
    """

    for folder in Path(tempfile.gettempdir()).glob(f"{TEMP_COPY_PREFIX}*"):
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)


def get_windows_thumbnail_via_copy(file_path: str, size: int = 320) -> Image.Image:
    """
    Copies the file to a temporary folder outside any SOLIDWORKS PDM vault
    view and asks Windows for the thumbnail of the copy.

    Inside a vault view the PDM shell extension takes over the file and the
    real thumbnail can't be extracted (HRESULT 0x8004B200). A plain copy
    outside the vault is an ordinary file again, so the regular SOLIDWORKS
    thumbnail handler can read the preview stored inside it -- much faster
    than opening the document in SOLIDWORKS.
    """

    source = Path(file_path).resolve()

    if not source.exists():
        raise WindowsThumbnailError(f"File not found: {file_path}")

    temp_folder = Path(tempfile.mkdtemp(prefix=TEMP_COPY_PREFIX))

    try:
        temp_copy = temp_folder / source.name

        try:
            shutil.copyfile(source, temp_copy)
        except Exception as error:
            raise WindowsThumbnailError(f"Could not copy file to temp: {error}")

        return get_windows_thumbnail(
            str(temp_copy),
            size=size,
            identity_path=str(source)
        )

    finally:
        shutil.rmtree(temp_folder, ignore_errors=True)
