"""Structured DOM node model for rendered documents.

Represents the output of the JS DOM walker as typed Python objects,
enabling Python-side filtering, rendering, and budget management.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class NodeType(Enum):
    """Type of DOM node emitted by the structured JS walker."""

    TEXT = "text"
    HEADING = "heading"
    INTERACTIVE = "interactive"
    IMAGE = "image"
    CONTAINER_START = "container_start"
    CONTAINER_END = "container_end"


@dataclass(slots=True)
class DomNode:
    """Single node emitted by the structured DOM walk."""

    type: NodeType
    depth: int
    ref: int | None = None
    role: str | None = None
    name: str | None = None
    text: str | None = None
    value: str | None = None
    level: int | None = None
    tag: str | None = None
    expanded: bool | None = None
    selected: bool | None = None
    checked: bool | None = None
    pressed: bool | None = None
    extra: dict[str, Any] | None = None


__all__ = ["DomNode", "NodeType", "parse_nodes"]


def parse_nodes(raw: list[dict[str, Any]]) -> list[DomNode]:
    """Convert raw JS dicts into typed DomNode instances."""
    result: list[DomNode] = []
    for d in raw:
        result.append(
            DomNode(
                type=NodeType(d["type"]),
                depth=d.get("depth", 0),
                ref=d.get("ref"),
                role=d.get("role"),
                name=d.get("name"),
                text=d.get("text"),
                value=d.get("value"),
                level=d.get("level"),
                tag=d.get("tag"),
                expanded=d.get("expanded"),
                selected=d.get("selected"),
                checked=d.get("checked"),
                pressed=d.get("pressed"),
                extra=d.get("extra"),
            )
        )
    return result
