"""Factories for permitted UI sources."""

from app.filesource.source import FileSource


def local_available(settings) -> bool:
    return bool(settings.ui_real_data_enabled and settings.source_xlsx_path and settings.attachments_dir)


def local_source(settings):
    return FileSource(settings.source_xlsx_path, settings.attachments_dir)
