from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict

from flask import Response

from helpers.api import ApiHandler, Input, Output, Request
from helpers import files

# --------------------------------------------------------------------------- #
# Format registry
# --------------------------------------------------------------------------- #
FORMATS: Dict[str, Dict[str, str]] = {
    "md":   {"ext": "md",   "pandoc": "markdown", "mime": "text/markdown; charset=utf-8", "binary": False},
    "txt":  {"ext": "txt",  "pandoc": "plain",    "mime": "text/plain; charset=utf-8",     "binary": False},
    "html": {"ext": "html", "pandoc": "html",     "mime": "text/html; charset=utf-8",      "binary": False},
    "pdf":  {"ext": "pdf",  "pandoc": "pdf",      "mime": "application/pdf",               "binary": True},
    "docx": {"ext": "docx", "pandoc": "docx",     "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "binary": True},
    "epub": {"ext": "epub", "pandoc": "epub",     "mime": "application/epub+zip",          "binary": True},
    "tex":  {"ext": "tex",  "pandoc": "latex",    "mime": "text/x-latex; charset=utf-8",   "binary": False},
    "rst":  {"ext": "rst",  "pandoc": "rst",      "mime": "text/x-rst; charset=utf-8",     "binary": False},
    "odt":  {"ext": "odt",  "pandoc": "odt",      "mime": "application/vnd.oasis.opendocument.text", "binary": True},
    "rtf":  {"ext": "rtf",  "pandoc": "rtf",      "mime": "application/rtf",               "binary": True},
}

# Resolved at call time (not import time): the plugin's startup setup may install
# pandoc after this module is first imported, and API handlers are cached for the
# life of the process.
def _pandoc_bin() -> str | None:
    return shutil.which("pandoc")


# PDF engines pandoc can drive, in preference order. xelatex stays first so anyone
# with a LaTeX/texlive install keeps the original default behavior; weasyprint is the
# lightweight fallback this plugin installs when no LaTeX engine is present.
PDF_ENGINES = ("xelatex", "lualatex", "pdflatex", "tectonic", "weasyprint", "wkhtmltopdf")


def _detect_pdf_engine() -> str | None:
    for engine in PDF_ENGINES:
        if shutil.which(engine):
            return engine
    return None


def _sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
    name = re.sub(r'_+', '_', name).strip('_ ')
    return name[:120] or "chat"


def _chat_to_markdown(chat_data: Dict[str, Any], clean: bool = False) -> str:
    lines: list[str] = []

    chat_name = chat_data.get("name") or "Untitled Chat"
    created_at = chat_data.get("created_at", "")
    export_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines.append(f"# {chat_name}")
    lines.append("")
    lines.append(f"- **Created**: {created_at}")
    lines.append(f"- **Exported**: {export_date}")
    lines.append("")
    lines.append("---")
    lines.append("")

    logs = chat_data.get("log", {}).get("logs", [])

    for entry in logs:
        entry_type = entry.get("type", "")
        heading = str(entry.get("heading", "")).strip()
        content = str(entry.get("content", "")).strip()
        kvps = entry.get("kvps") or {}

        # In clean mode, skip everything except user and response
        if clean and entry_type not in ("user", "response"):
            continue

        # Skip pure progress indicators
        if entry_type == "util" and "progress" in kvps and not heading:
            continue

        if entry_type == "user":
            lines.append("## User")
            lines.append("")
            if content:
                lines.append(content)
            lines.append("")

        elif entry_type == "response":
            if not content:
                continue
            lines.append("## Assistant")
            lines.append("")
            lines.append(content)
            lines.append("")

        elif entry_type == "agent":
            display_content = _extract_agent_content(content, heading)
            if display_content:
                if heading:
                    lines.append(f"## Agent \u2014 {heading}")
                else:
                    lines.append("## Agent (internal)")
                lines.append("")
                lines.append(display_content)
                lines.append("")

        elif entry_type == "code_exe":
            lines.append("## Code Execution")
            lines.append("")
            if content:
                clean_heading = re.sub(r'icon://\S+\s*', '', heading).strip()
                if clean_heading:
                    lines.append(f"**{clean_heading}**")
                    lines.append("")
                lines.append("```")
                lines.append(content)
                lines.append("```")
            lines.append("")

        elif entry_type == "util":
            if heading and heading not in ("", " "):
                lines.append(f"## System \u2014 {heading}")
                lines.append("")

    return "\n".join(lines)


def _extract_agent_content(content: str, heading: str = "") -> str:
    if not content:
        return ""
    try:
        data = json.loads(content)
        parts = []
        if data.get("headline"):
            parts.append(f"**{data['headline']}**")
        thoughts = data.get("thoughts", [])
        if thoughts and isinstance(thoughts, list):
            parts.append("*Thoughts:* " + " | ".join(str(t) for t in thoughts[:5]))
        tool = data.get("tool_name")
        if tool:
            tool_args = data.get("tool_args", {})
            args_summary = json.dumps(tool_args, indent=2) if tool_args else ""
            parts.append(f"**Tool:** `{tool}`")
            if args_summary:
                parts.append(f"```json\n{args_summary}\n```")
        return "\n\n".join(parts) if parts else ""
    except (json.JSONDecodeError, TypeError):
        return content[:500] + ("..." if len(content) > 500 else "")


def _convert_with_pandoc(md_content: str, output_format: str, output_path: str) -> tuple[bool, str]:
    fmt_info = FORMATS.get(output_format)
    if not fmt_info:
        return False, f"Unsupported format '{output_format}'."

    pandoc_bin = _pandoc_bin()
    if not pandoc_bin:
        return False, "pandoc is not installed."

    pandoc_fmt = fmt_info["pandoc"]

    # Write markdown to a temp file - needed for PDF/xelatex and other formats
    # that don't work well with stdin piping
    tmpdir = os.path.dirname(output_path)
    input_path = os.path.join(tmpdir, "_input.md")
    try:
        with open(input_path, "w", encoding="utf-8") as fh:
            fh.write(md_content)
    except OSError as exc:
        print(f"[chat_export] failed to write temp input: {exc}")
        return False, f"Failed to write temp input: {exc}"

    cmd = [
        pandoc_bin,
        "-f", "markdown",
        "-t", pandoc_fmt,
        "-o", output_path,
        "--wrap=none",
        input_path,
    ]

    if output_format == "pdf":
        engine = _detect_pdf_engine()
        if not engine:
            return False, (
                "No PDF engine is available. Install one of: "
                + ", ".join(PDF_ENGINES)
                + " (weasyprint is the lightest)."
            )
        cmd.insert(-2, f"--pdf-engine={engine}")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            err = (proc.stderr or "").strip()
            print(f"[chat_export] pandoc error: {err[:500]}")
            return False, f"pandoc failed: {err[:300] or 'unknown error'}"
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            return True, ""
        return False, "pandoc produced no output."
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
        print(f"[chat_export] pandoc failed: {exc}")
        return False, f"pandoc failed: {exc}"

def _strip_markdown(md: str) -> str:
    text = md
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\*{1,3}([^*]+)\*{1,3}', r'\1', text)
    text = re.sub(r'_{1,3}([^_]+)_{1,3}', r'\1', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    text = re.sub(r'```\w*\n?', '', text)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    text = re.sub(r'^---+$', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


class ExportChat(ApiHandler):
    """Export a chat conversation in the requested format."""

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["POST"]

    async def process(self, input: Input, request: Request) -> Output:
        ctxid = str(input.get("context", "")).strip()
        fmt = str(input.get("format", "md")).strip().lower()
        clean = bool(input.get("clean", False))

        if not ctxid:
            return Response("Missing context id", 400)

        # Reject anything that isn't a plain context id before it touches a path —
        # `context` is caller-supplied and is interpolated into a filesystem path
        # whose contents we return, so a value like "../../secret" must not slip
        # through (path traversal / arbitrary file read).
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ctxid):
            return Response("Invalid context id", 400)

        if fmt not in FORMATS:
            return Response(
                f"Unsupported format '{fmt}'. Supported: {', '.join(FORMATS.keys())}",
                400,
            )

        chat_file = files.get_abs_path("usr/chats", ctxid, "chat.json")
        # Defense in depth: confirm the resolved path stays inside usr/chats.
        chats_root = os.path.realpath(files.get_abs_path("usr/chats"))
        if not os.path.realpath(chat_file).startswith(chats_root + os.sep):
            return Response("Invalid context id", 400)
        if not os.path.isfile(chat_file):
            return Response("Chat not found", 404)

        try:
            with open(chat_file, "r", encoding="utf-8") as fh:
                chat_data = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            return Response(f"Failed to read chat: {exc}", 500)

        md_content = _chat_to_markdown(chat_data, clean=clean)

        chat_name = chat_data.get("name") or "chat"
        date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
        base_name = f"{_sanitize_filename(chat_name)}-{date_str}"

        fmt_info = FORMATS[fmt]
        ext = fmt_info["ext"]
        mime = fmt_info["mime"]
        output_filename = f"{base_name}.{ext}"

        # For native text formats, skip pandoc entirely
        if fmt in ("md", "txt"):
            content_bytes = md_content.encode("utf-8")
            if fmt == "txt":
                content_bytes = _strip_markdown(md_content).encode("utf-8")
            return Response(
                content_bytes,
                status=200,
                mimetype=mime,
                headers={
                    "Content-Disposition": f'attachment; filename="{output_filename}"',
                    "Content-Length": str(len(content_bytes)),
                },
            )

        # For other formats, use pandoc
        if not _pandoc_bin():
            content_bytes = md_content.encode("utf-8")
            fallback_name = f"{base_name}.md"
            return Response(
                content_bytes,
                status=200,
                mimetype="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{fallback_name}"',
                    "Content-Length": str(len(content_bytes)),
                    "X-Chat-Export-Fallback": "true",
                },
            )

        with tempfile.TemporaryDirectory(prefix="chat_export_") as tmpdir:
            output_path = os.path.join(tmpdir, output_filename)
            success, conv_err = _convert_with_pandoc(md_content, fmt, output_path)

            if not success:
                return Response(
                    conv_err or f"Failed to convert to {fmt}.",
                    500,
                )

            try:
                with open(output_path, "rb") as fh:
                    file_data = fh.read()
            except OSError as exc:
                return Response(f"Failed to read converted file: {exc}", 500)

            return Response(
                file_data,
                status=200,
                mimetype=mime,
                headers={
                    "Content-Disposition": f'attachment; filename="{output_filename}"',
                    "Content-Length": str(len(file_data)),
                },
            )
