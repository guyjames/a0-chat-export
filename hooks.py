"""Framework runtime hooks (run in /opt/venv-a0), called by the plugin installer/uninstaller."""


def install():
    """Called once after the plugin is placed — install the document converters
    (pandoc + a PDF engine) right away, without waiting for a container restart."""
    from usr.plugins.chat_export.helpers import setup

    setup.ensure()


def uninstall():
    """Called before the plugin dir is deleted — remove the converters this plugin
    installed (and only those), leaving the system as it was found."""
    from usr.plugins.chat_export.helpers import setup

    setup.cleanup()
