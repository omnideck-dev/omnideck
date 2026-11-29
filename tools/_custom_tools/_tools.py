"""The agent tools for creating, finding and running custom tools."""

from __future__ import annotations

from tools._events import Publish

from ._create_custom_tool import CreateCustomTool
from ._lookup_custom_tools import LookupCustomTools
from ._registry import CustomToolRegistry
from ._run_custom_tool import RunCustomTool


class CustomTools(CreateCustomTool, LookupCustomTools, RunCustomTool):
    """The custom tool agent tools over one registry.

    Args:
        registry: Where the custom tools are saved.
        publish: Tells the user when a tool is created.
    """

    def __init__(self, registry: CustomToolRegistry, *, publish: Publish) -> None:
        self._registry = registry
        self._publish = publish
        self._installed_packages: set[str] = set()
