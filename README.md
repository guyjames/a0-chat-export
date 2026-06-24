# Chat Export Plugin

Export full Agent Zero chat conversations in multiple formats.

## Supported Formats

| Format | Extension | Description |
|--------|-----------|-------------|
| Markdown | `.md` | Clean markdown with metadata header |
| Plain Text | `.txt` | Stripped of markdown formatting |
| PDF | `.pdf` | Via pandoc (XeLaTeX if installed, else WeasyPrint) |
| Word | `.docx` | Microsoft Word format |
| HTML | `.html` | Standalone HTML |
| EPUB | `.epub` | E-book format |
| LaTeX | `.tex` | LaTeX source |
| reStructuredText | `.rst` | Sphinx/RST format |
| OpenDocument | `.odt` | LibreOffice Writer |
| Rich Text | `.rtf` | Rich Text Format |

## Features

### Full / Clean Mode
The export dropdown includes a **Full / Clean** toggle:
- **Full** — exports everything: user messages, assistant responses, agent thinking, code execution, system messages
- **Clean** — exports only **User** and **Assistant** messages, stripping out all internal processing details

### Smart Content Formatting
- User and assistant messages rendered naturally
- Agent entries show headline, thoughts summary, and tool calls
- Code execution entries wrapped in code blocks with cleaned headings
- System/utility progress messages filtered out
- Metadata header with chat name, creation date, and export date

### Graceful Fallback
- Markdown (.md) and Plain Text (.txt) work without pandoc
- If pandoc is not yet available, other formats fall back to .md — and the UI now
  tells you this happened instead of silently returning Markdown

## Usage

1. Open a chat in the Agent Zero web UI
2. Click the **Export** button in the bottom action bar (next to Pause Agent / Nudge)
3. Choose **Full** or **Clean** mode
4. Select your desired format
5. The file downloads automatically

## Requirements

These are **installed automatically** on first startup (see Installation) — you
normally don't need to do anything:

- **pandoc** — required for PDF, DOCX, HTML, EPUB, LaTeX, reST, ODT, RTF export
- **A PDF engine** — for `.pdf` output. The plugin installs **WeasyPrint** (a
  lightweight, pure-Python HTML→PDF engine, no LaTeX needed). If you already have
  a LaTeX engine (XeLaTeX/LuaLaTeX/etc.) it is preferred and used instead.
- Markdown (.md) and Plain Text (.txt) work without any external tools

## Installation

Install the plugin through the Agent Zero plugin UI. When it's placed, the plugin's
install hook runs `apt-get install -y pandoc weasyprint` so every format works
without a container restart. The same step also runs on each server start, so the
converters survive a container recreate. It's best-effort and never blocks Agent
Zero — until it finishes, non-text formats fall back to Markdown (the UI tells you).

To install the converters manually instead (e.g. for full LaTeX PDF fidelity):

```bash
apt-get install -y pandoc weasyprint
# optional, for LaTeX-typeset PDFs instead of WeasyPrint:
apt-get install -y texlive-xetex texlive-fonts-recommended
```

## Uninstall

Uninstalling through the plugin UI runs the plugin's uninstall hook, which
`apt-get remove --purge`es **only** the converters this plugin installed (tracked by
`.installed-pandoc` / `.installed-weasyprint` markers) and `autoremove`s the
dependencies they pulled in. A pandoc or WeasyPrint you had installed yourself is
left untouched. The plugin leaves no files, services, or PATH/config changes behind.

## Architecture

```
chat_export/
├── plugin.yaml              # Plugin metadata
├── README.md                # This file
├── hooks.py                 # install()/uninstall() lifecycle hooks
├── webui/
│   └── thumbnail.png        # Plugin icon
├── api/
│   └── export_chat.py       # Backend API handler
├── helpers/
│   └── setup.py             # ensure()/cleanup() — installs/removes converters
└── extensions/
    ├── python/
    │   └── startup_migration/
    │       └── _50_chat_export_setup.py  # runs setup.ensure() on each boot
    └── webui/
        └── chat-input-bottom-actions-start/
            └── export-button.html  # Frontend button + dropdown
```

- `api/export_chat.py` — Backend API handler that reads chat.json, converts to Markdown, then uses pandoc for format conversion
- `extensions/webui/chat-input-bottom-actions-start/export-button.html` — Frontend button with format dropdown, placed in the chat bottom action bar
- `plugin.yaml` — Plugin metadata

## API Endpoint

`POST /plugins/chat_export/export_chat`

**Parameters:**
- `context` (string, required) — Chat ID
- `format` (string, required) — One of: md, txt, pdf, docx, html, epub, tex, rst, odt, rtf
- `clean` (boolean, optional) — If true, export only user and assistant messages (default: false)

**Response:** File download with appropriate Content-Type and Content-Disposition headers.

## Export File Naming

Exported files are named: `<chat-name>-<date>.<ext>`
- Chat name is sanitized for filesystem compatibility
- Date is in YYYYMMDD format (UTC)
