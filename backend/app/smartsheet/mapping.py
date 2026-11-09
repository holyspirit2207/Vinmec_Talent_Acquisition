"""Map Smartsheet response objects into frozen T0 contracts."""

from __future__ import annotations

from pydantic import ValidationError

from app.contracts import ConnectorError, SourceAttachment, SourceCell, SourceColumn
from .errors import failure


def checked(mapper, raw: object, *args):
    """Normalize malformed nested API objects to the connector taxonomy."""
    if not isinstance(raw, dict):
        raise failure("invalid_response")
    try:
        return mapper(raw, *args)
    except ConnectorError:
        raise
    except (KeyError, TypeError, ValueError, ValidationError):
        raise failure("invalid_response") from None


def validated(model, **values):
    """Normalize frozen-model validation failures from successful API data."""
    try:
        return model(**values)
    except (TypeError, ValueError, ValidationError):
        raise failure("invalid_response") from None


def column(raw: dict) -> SourceColumn:
    return SourceColumn(column_id=str(raw["id"]), title=str(raw.get("title", "")),
        column_type=str(raw.get("type", "")), position=int(raw.get("index", raw.get("position", 0))),
        primary=bool(raw.get("primary", False)))


def cell(raw: dict) -> SourceCell:
    return SourceCell(column_id=str(raw["columnId"]), raw_value=raw.get("value"),
                      display_value=raw.get("displayValue"))


def attachment(raw: dict, default_parent_id: str = "") -> SourceAttachment:
    kind = str(raw.get("attachmentType", raw.get("type", "")))
    return SourceAttachment(attachment_id=str(raw["id"]), name=str(raw.get("name", "")),
        attachment_type=kind, parent_type=str(raw.get("parentType", "ROW")),
        parent_id=str(raw.get("parentId", default_parent_id)), mime_type=raw.get("mimeType"),
        size_bytes=raw.get("sizeInKb") * 1024 if isinstance(raw.get("sizeInKb"), int) else raw.get("sizeBytes"),
        external_url=raw.get("url") if kind != "FILE" else None,
        version=str(raw["version"]) if raw.get("version") is not None else None)
