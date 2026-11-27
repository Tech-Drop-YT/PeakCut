"""A temporary https address, only for coming back from signing in to TikTok (or Instagram).

TikTok and Instagram send someone back after signing in only to an https address, never to http://127.0.0.1.
PeakCut on your own computer has no https address. So, only when you ask for it, a free Cloudflare tunnel
("cloudflared", installed separately) gives this computer a temporary https address, such as
https://some-words.trycloudflare.com.

That address is not a way into PeakCut. Anything asked of it is refused, except the one page a platform sends
you back to after signing in, and that page only forwards you on to PeakCut at its own address (see
server.py). The tunnel stops when PeakCut stops; the next one gets a new address.
"""
from __future__ import annotations

import atexit
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse

from . import config

_lock = threading.Lock()
_proc = None
_url = ""


def available() -> bool:
    return bool(shutil.which("cloudflared"))


def url() -> str:
    """The https address to come back to: one set in .env (PEAKCUT_CALLBACK_URL) first, else the running tunnel's."""
    fixed = (config.env("PEAKCUT_CALLBACK_URL") or "").strip().rstrip("/")
    if fixed.startswith("https://"):
        return fixed
    return _url if _proc is not None and _proc.poll() is None else ""


def host() -> str:
    return (urlparse(url()).hostname or "").lower()


def start(wait: float = 40.0) -> str:
    """Start the tunnel (once) and return its address."""
    global _proc, _url
    with _lock:
        if url():
            return url()
        if not available():
            raise RuntimeError("cloudflared isn't installed on this computer yet.")
        _proc = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{config.PORT}"],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        found, began = "", time.time()
        while time.time() - began < wait and _proc.poll() is None:
            line = _proc.stdout.readline()
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line or "")
            if m:
                found = m.group(0)
                break
        if not found:
            stop()
            raise RuntimeError("Cloudflare didn't give an address. Check the internet connection and try again.")
        _url = found
        # keep reading its output, or it stops once the pipe is full
        threading.Thread(target=lambda p=_proc: [None for _ in p.stdout], daemon=True).start()
        return _url


def stop():
    global _proc, _url
    p, _proc, _url = _proc, None, ""
    if p is not None and p.poll() is None:
        p.terminate()


atexit.register(stop)     # the tunnel never outlives PeakCut
