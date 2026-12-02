"""Identify a file's format from its content against a pinned PRONOM release, with fido."""

from dd_format_id.identify import (
    CONTAINER,
    EXTENSION,
    NONE,
    SIGNATURE,
    ExtensionIdentifier,
    FidoIdentifier,
    FidoUnavailableError,
    Identification,
    Identifier,
    PinnedSignatures,
    default_identifier,
    guess_media_type,
)

__all__ = [
    "CONTAINER",
    "EXTENSION",
    "NONE",
    "SIGNATURE",
    "ExtensionIdentifier",
    "FidoIdentifier",
    "FidoUnavailableError",
    "Identification",
    "Identifier",
    "PinnedSignatures",
    "default_identifier",
    "guess_media_type",
]
