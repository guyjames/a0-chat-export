from helpers.extension import Extension
from usr.plugins.chat_export.helpers import setup


class ChatExportSetup(Extension):
    """Runs once at framework startup. Ensures pandoc + a PDF engine are installed
    so every export format works (degrades to Markdown if install fails)."""

    def execute(self, **kwargs):
        setup.ensure()
