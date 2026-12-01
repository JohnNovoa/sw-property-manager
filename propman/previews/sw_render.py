"""
Renders a preview of a part/assembly through SOLIDWORKS itself.

Slow (opens the document), so it only runs when the user asks for it.
Windows thumbnails (windows_thumbnail.py) are tried first by the UI.

The call sequence was recovered from a recorded "Save As image" macro after
ModelDoc2.SaveBMP() and IModelDocExtension.SaveAs() silently failed: keep
SaveAs3, and keep activating the document first (SaveAs3 captures whatever
document is active in the SOLIDWORKS window, not necessarily the one just
opened).
"""

import tempfile
import uuid
from pathlib import Path

import pythoncom
import win32com.client
from PIL import Image

from propman.sw.api import get_com_value

SW_STANDARD_VIEW_ISOMETRIC = 7
SW_WINDOW_MAXIMIZED = 1
SW_SAVE_AS_OPTIONS_COPY = 2


def render_preview(sw_api, file_path, file_type):
    """Saves an isometric PNG of the file (opening it if needed, closing only what it opened). Returns a PIL image."""
    already_open = sw_api.find_open_document(file_path)
    model = already_open or sw_api.open_document(file_path, file_type)
    tmp_path = Path(tempfile.gettempdir()) / f"sw_property_manager_preview_{uuid.uuid4().hex}.png"

    try:
        errors = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        sw_api.sw_app.ActivateDoc3(get_com_value(model.GetTitle), False, 0, errors)

        try:
            model.ShowNamedView2("*Isometric", SW_STANDARD_VIEW_ISOMETRIC)
            model.ViewZoomtofit2()
            model.ActiveView.FrameState = SW_WINDOW_MAXIMIZED
        except Exception:
            pass  # cosmetic: the saved view is used instead

        status = model.SaveAs3(str(tmp_path), 0, SW_SAVE_AS_OPTIONS_COPY)
        if status != 0:
            raise RuntimeError(
                f"SOLIDWORKS could not render a preview for: {file_path} "
                f"(swFileSaveError_e={status})"
            )

        image = Image.open(tmp_path)
        image.load()
        return image.convert("RGB")
    finally:
        if already_open is None:  # never close a document the user has open
            sw_api.close_model(model)
        tmp_path.unlink(missing_ok=True)
