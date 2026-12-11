"""Render selected browser documents into agent-readable data."""

from browser._core._rendering._model import RenderedDocument
from browser._core._rendering._renderer import DEFAULT_BUDGET, render_document

__all__ = ["DEFAULT_BUDGET", "RenderedDocument", "render_document"]
