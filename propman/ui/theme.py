"""
Default theme: graphite header, cool grey ground, teal accent, amber for
changes waiting to be applied. A company can brand the window from config.json:

    "branding": {
        "app_title": "Property Manager",
        "logo_path": "branding/logo.png",      # PNG/GIF, shown in the header
        "icon_path": "branding/icon.png",      # PNG/GIF window icon
        "font_family": "Segoe UI",             # must be installed on the machine
        "colors": {"accent": "#0B5FFF", "header": "#14213D"}
    }

Any missing key keeps the default. The "changed" and "danger" colours carry
meaning (pending change / read-only), so keep them distinguishable if you
override them.
"""

import tkinter.font as tkfont

DEFAULT_COLORS = {
    "background": "#E9EDF1",   # window ground
    "surface": "#FFFFFF",      # panels and fields
    "raised": "#F6F8FA",       # side panel, table headings
    "text": "#1C2730",
    "heading": "#1C2730",
    "muted": "#52616E",
    "border": "#CBD3DB",
    "header": "#1C2730",       # title bar
    "header_text": "#FFFFFF",
    "header_muted": "#B8C5CF",
    "accent": "#0D6B66",
    "accent_hover": "#09504C",
    "accent_text": "#FFFFFF",
    "selection": "#D7ECEA",
    "changed": "#FFF1D6",      # field / row with a pending change
    "changed_text": "#6B3F00",
    "changed_mark": "#C98A1B",
    "danger": "#8A2A1F",       # read-only files
    "danger_bg": "#FBE8E5",
}

HEADING_FAMILIES = ("Bahnschrift SemiBold", "Bahnschrift", "Segoe UI Semibold", "Segoe UI")
DEFAULT_FONT_FAMILY = "Segoe UI"

COLORS = dict(DEFAULT_COLORS)
_font_family = DEFAULT_FONT_FAMILY
_heading_family = "Segoe UI"


def configure(branding):
    """Applies the branding section of the config. Call after the Tk root exists, before building widgets."""
    global _font_family, _heading_family

    COLORS.clear()
    COLORS.update(DEFAULT_COLORS)

    branding = branding or {}
    for key, value in (branding.get("colors") or {}).items():
        if key in DEFAULT_COLORS and isinstance(value, str) and value.strip():
            COLORS[key] = value.strip()

    try:
        installed = set(tkfont.families())
    except Exception:
        installed = set()

    family = (branding.get("font_family") or "").strip()
    _font_family = family if family and family in installed else DEFAULT_FONT_FAMILY
    if family and family in installed:
        _heading_family = family
    else:
        _heading_family = next((f for f in HEADING_FAMILIES if f in installed), DEFAULT_FONT_FAMILY)


def font(size=10, bold=False):
    return (_font_family, size, "bold" if bold else "normal")


def heading_font(size=13):
    # "Bahnschrift SemiBold" is its own family; other families need the bold flag.
    bold = "semibold" not in _heading_family.lower()
    return (_heading_family, size, "bold" if bold else "normal")


def apply_style(style):
    style.theme_use("clam")
    c = COLORS

    style.configure(".", background=c["background"], foreground=c["text"], font=font(10),
                    bordercolor=c["border"], lightcolor=c["surface"], darkcolor=c["border"],
                    troughcolor=c["background"], focuscolor=c["accent"])
    style.configure("TFrame", background=c["background"])
    style.configure("Surface.TFrame", background=c["surface"])
    style.configure("Raised.TFrame", background=c["raised"])
    style.configure("Footer.TFrame", background=c["surface"])

    style.configure("TLabel", background=c["background"], foreground=c["text"])
    for prefix, bg in (("", c["background"]), ("Surface.", c["surface"]), ("Raised.", c["raised"])):
        style.configure(f"{prefix}TLabel", background=bg, foreground=c["text"])
        style.configure(f"{prefix}Muted.TLabel", background=bg, foreground=c["muted"], font=font(9))
        style.configure(f"{prefix}Heading.TLabel", background=bg, foreground=c["heading"],
                        font=heading_font(16))
        style.configure(f"{prefix}Group.TLabel", background=bg, foreground=c["heading"],
                        font=heading_font(12))
        style.configure(f"{prefix}Was.TLabel", background=bg, foreground="#7A6347", font=font(9))
    style.configure("Header.TLabel", background=c["header"], foreground=c["header_text"],
                    font=heading_font(15))
    style.configure("HeaderMuted.TLabel", background=c["header"], foreground=c["header_muted"],
                    font=font(9))
    style.configure("Footer.TLabel", background=c["surface"], foreground=c["text"])
    style.configure("FooterStrong.TLabel", background=c["surface"], foreground=c["changed_text"],
                    font=font(10, bold=True))
    style.configure("FooterMuted.TLabel", background=c["surface"], foreground=c["muted"], font=font(9))
    style.configure("Danger.TLabel", background=c["danger_bg"], foreground=c["danger"], font=font(9),
                    padding=(8, 2))

    style.configure("TCheckbutton", background=c["background"], foreground=c["text"])
    style.map("TCheckbutton", background=[("active", c["background"])])
    style.configure("Surface.TCheckbutton", background=c["surface"])
    style.map("Surface.TCheckbutton", background=[("active", c["surface"])])
    style.configure("Raised.TCheckbutton", background=c["raised"])
    style.map("Raised.TCheckbutton", background=[("active", c["raised"])])

    # Buttons
    style.configure("TButton", font=font(9), background=c["surface"], foreground=c["text"],
                    bordercolor="#B9C3CC", lightcolor=c["surface"], darkcolor=c["surface"],
                    relief="solid", borderwidth=1, padding=(12, 5), focuscolor=c["accent"])
    style.map("TButton", background=[("disabled", c["raised"]), ("active", "#EEF2F5")],
              foreground=[("disabled", "#8C98A3")])
    style.configure("Primary.TButton", font=font(10, bold=True), background=c["accent"],
                    foreground=c["accent_text"], bordercolor=c["accent"], lightcolor=c["accent"],
                    darkcolor=c["accent"], padding=(16, 7))
    style.map("Primary.TButton",
              background=[("disabled", "#A9C9C6"), ("active", c["accent_hover"])],
              foreground=[("disabled", c["accent_text"])])
    style.configure("Header.TButton", font=font(9), background=c["header"], foreground=c["header_text"],
                    bordercolor="#4A5A67", lightcolor=c["header"], darkcolor=c["header"], padding=(12, 5))
    style.map("Header.TButton", background=[("disabled", c["header"]), ("active", "#2A3742")],
              foreground=[("disabled", "#6F7E8A")])
    style.configure("Chip.TButton", font=font(9), padding=(8, 3))
    style.configure("Link.TButton", font=font(9), background=c["surface"], foreground=c["accent"],
                    borderwidth=0, relief="flat", padding=(4, 2))
    style.map("Link.TButton", background=[("active", c["surface"])])

    # Fields: white, amber while a change is pending
    for prefix, bg, fg in (("", c["surface"], c["text"]), ("Changed.", c["changed"], c["changed_text"])):
        style.configure(f"{prefix}TEntry", fieldbackground=bg, foreground=fg, padding=(6, 4),
                        bordercolor="#B9C3CC" if not prefix else c["changed_mark"])
        style.configure(f"{prefix}TCombobox", fieldbackground=bg, foreground=fg, padding=(6, 3),
                        arrowcolor=c["muted"], bordercolor="#B9C3CC" if not prefix else c["changed_mark"])
        style.map(f"{prefix}TCombobox", fieldbackground=[("readonly", bg), ("disabled", c["raised"])],
                  foreground=[("readonly", fg)], selectbackground=[("readonly", bg)],
                  selectforeground=[("readonly", fg)])

    # Tree
    style.configure("Treeview", background=c["raised"], fieldbackground=c["raised"], foreground=c["text"],
                    rowheight=26, borderwidth=0, font=font(10))
    style.map("Treeview", background=[("selected", c["selection"])], foreground=[("selected", c["text"])])
    style.configure("Treeview.Heading", background=c["raised"], foreground=c["muted"], font=font(9),
                    relief="flat")
    style.configure("Data.Treeview", background=c["surface"], fieldbackground=c["surface"])

    # Tabs
    style.configure("TNotebook", background=c["background"], borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", background=c["background"], foreground=c["muted"], padding=(14, 6),
                    borderwidth=0, font=font(10))
    style.map("TNotebook.Tab", background=[("selected", c["surface"])],
              foreground=[("selected", c["heading"])])

    style.configure("TSeparator", background=c["border"])
    style.configure("Horizontal.TProgressbar", background=c["accent"], troughcolor="#E3E8ED",
                    bordercolor="#E3E8ED", lightcolor=c["accent"], darkcolor=c["accent"], thickness=8)
    style.configure("Vertical.TScrollbar", background=c["raised"], troughcolor=c["background"],
                    bordercolor=c["background"], arrowcolor=c["muted"])
