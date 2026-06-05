"""Chat Export plugin setup.

Ensures the document converters this plugin shells out to are present:

  * ``pandoc``     — required for every non-markdown/plain-text format
                     (docx, html, epub, latex, rst, odt, rtf, and PDF).
  * ``weasyprint`` — a lightweight, pure-Python PDF engine for pandoc, so PDF
                     export works without a full LaTeX/texlive install. If a
                     LaTeX engine (xelatex/…) is already present it is preferred
                     and used instead — this is only the fallback.

Both are installed via the system package manager (the Agent Zero base image is
Debian/Kali-based and the container runs as root). Best-effort: every step logs
and returns instead of raising, so a setup failure can never block A0 startup —
the plugin simply degrades to markdown export until the tools are available.
"""

from __future__ import annotations

import os
import shutil
import subprocess

PLUGIN_NAME = "chat_export"

# One marker per tool WE installed, so an uninstall could remove only what this
# plugin added and never a pandoc/weasyprint the user installed themselves.
MARKERS = {
    "pandoc": ".installed-pandoc",
    "weasyprint": ".installed-weasyprint",
}

# apt package name per command we need on PATH.
APT_PACKAGES = {
    "pandoc": "pandoc",
    "weasyprint": "weasyprint",
}


def _log(msg: str) -> None:
    try:
        from helpers.print_style import PrintStyle

        PrintStyle(font_color="cyan").print(f"[{PLUGIN_NAME}] {msg}")
    except Exception:
        print(f"[{PLUGIN_NAME}] {msg}")


def _plugin_dir() -> str:
    from helpers import files

    return files.get_abs_path("usr", "plugins", PLUGIN_NAME)


def _drop_marker(tool: str) -> None:
    try:
        path = os.path.join(_plugin_dir(), MARKERS[tool])
        with open(path, "w") as fh:
            fh.write(f"{tool} installed by the {PLUGIN_NAME} plugin\n")
    except Exception:
        pass


def _apt_install(packages: list[str]) -> bool:
    """apt-get install the given packages. Runs `apt-get update` first only if the
    initial install fails (package lists can be stale on a rolling base image)."""
    apt = shutil.which("apt-get")
    if not apt:
        _log("apt-get not found; cannot install converters automatically")
        return False
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
    install_cmd = [apt, "install", "-y", "--no-install-recommends", *packages]
    for attempt in range(2):
        try:
            res = subprocess.run(
                install_cmd, capture_output=True, text=True, timeout=900, env=env
            )
            if res.returncode == 0:
                return True
            _log(
                "apt install failed"
                + (" (retrying after apt-get update)" if attempt == 0 else "")
                + ": "
                + (res.stderr.strip() or res.stdout.strip())[:300]
            )
        except Exception as exc:
            _log(f"apt install error: {exc}")
        if attempt == 0:
            try:
                subprocess.run(
                    [apt, "update"], capture_output=True, text=True, timeout=900, env=env
                )
            except Exception as exc:
                _log(f"apt update error: {exc}")
                return False
    return False


def ensure() -> None:
    """Install any missing converters. Safe to call on every startup — it no-ops
    once the tools are present."""
    missing = [tool for tool in APT_PACKAGES if not shutil.which(tool)]
    if not missing:
        return

    _log(
        "installing document converters ("
        + ", ".join(missing)
        + ") — first run only, this can take a minute..."
    )
    _apt_install([APT_PACKAGES[tool] for tool in missing])

    for tool in missing:
        if shutil.which(tool):
            _drop_marker(tool)
            _log(f"{tool} ready")
        else:
            _log(f"{tool} still unavailable — exports needing it fall back to Markdown")


def cleanup() -> None:
    """Runs on uninstall (hooks.uninstall). Reverses the out-of-tree change ensure()
    made: apt-removes pandoc / weasyprint, but ONLY the ones THIS plugin installed
    (a marker is present). A pandoc/weasyprint the user already had is left alone.
    Best-effort — never raises. The plugin dir (and its markers) is deleted by the
    framework afterwards."""
    plugin_dir = _plugin_dir()
    ours = [
        tool
        for tool, marker in MARKERS.items()
        if os.path.exists(os.path.join(plugin_dir, marker))
    ]

    if ours:
        apt = shutil.which("apt-get")
        if not apt:
            _log("apt-get not found; cannot remove converters automatically")
        else:
            pkgs = [APT_PACKAGES[tool] for tool in ours]
            env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
            _log("removing converters this plugin installed: " + ", ".join(pkgs))
            try:
                subprocess.run(
                    [apt, "remove", "--purge", "-y", *pkgs],
                    capture_output=True, text=True, timeout=600, env=env,
                )
                # Drop the dependencies they pulled in (pango/cairo/…) that nothing
                # else needs now, so uninstall leaves no orphaned system packages.
                subprocess.run(
                    [apt, "autoremove", "--purge", "-y"],
                    capture_output=True, text=True, timeout=600, env=env,
                )
            except Exception as exc:
                _log(f"apt remove error: {exc}")

    # Remove our markers explicitly (harmless if the dir is about to be deleted).
    for marker in MARKERS.values():
        try:
            os.remove(os.path.join(plugin_dir, marker))
        except OSError:
            pass
