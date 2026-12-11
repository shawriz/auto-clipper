"""Loaded automatically by Python when ALL IN ONE starts a script (it puts this folder on PYTHONPATH).
Under ALL IN ONE nothing should open a black console window (ffmpeg, yt-dlp, helper scripts ...),
so every program started from inside gets CREATE_NO_WINDOW. Run from a .bat by hand -> not active."""
import os

if os.name == "nt" and os.environ.get("AIO_QUIET"):
    import subprocess

    _orig_init = subprocess.Popen.__init__

    def _quiet_init(self, *args, **kw):
        if not kw.get("creationflags"):
            kw["creationflags"] = 0x08000000          # CREATE_NO_WINDOW
        _orig_init(self, *args, **kw)

    subprocess.Popen.__init__ = _quiet_init
