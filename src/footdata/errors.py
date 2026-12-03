"""Exceptions raised by footdata."""

from __future__ import annotations


class FootdataError(Exception):
    """Base class for all footdata errors."""


class NotAvailableError(FootdataError):
    """The requested data kind (or match) is not offered by this source."""


class UnknownCompetitionError(FootdataError):
    """The competition or season name could not be resolved in the catalog."""


class SchemaError(FootdataError):
    """A frame does not conform to the canonical schema."""
