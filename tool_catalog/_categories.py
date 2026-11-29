"""Tool categories — the assignable unit a skill grants.

A tool category groups related tools under a stable id; a skill grants tool
categories, never individual tools. ``ToolCatalog.categories()`` returns every category
with the tools it currently grants — feature-gated static categories carry a
fixed tool set, integration-backed categories take their tools and connection
state from the integrations subsystem. Callers work only with the returned
``ToolCategory`` objects.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agents import ProfileLookup
from brokering import operation_for_id
from integrations import ConnectionSnapshot
from providers import VisionModel
from routines import RoutineStore, make_routine_tools
from tools import (
    CustomToolRegistry, CustomTools, MemoryStore, Publish, Scratchpad, VirtualComputer, connection_tools, make_fetch_url_tool,
)

@dataclass(frozen=True)
class ToolCategory:
    """A tool category and the tools it currently grants.

    Attributes:
        id: Stable identifier referenced by skill records.
        label: Human-readable name for the UI.
        description: One-line summary for the UI.
        tools: The tool callables this category currently grants — empty for an
            integration-backed category with nothing connected.
        connected: Whether the backing integration is connected — None for a
            static category, which has no connection concept.
    """

    id: str
    label: str
    description: str
    tools: list[Callable[..., Any]]
    connected: bool | None = None
    connection_id: str | None = None
    operations: tuple[dict[str, Any], ...] = ()


class ToolCatalog:
    """Builds every agent tool once and groups the tools into categories.

    Args:
        container_home: The virtual computer's home folder.
        fetch_dir: Where the fetch tool saves fetched pages and files.
        conversations_dir: The folder holding every conversation's folder.
        conversation_id: Returns the id of the conversation the current tool call belongs to.
        publish: Sends the tools' events to the user.
        vision: The vision model the image, page and screen inspection tools ask.
        memory: Where the memory tools keep memories.
        custom_tools: Where the custom tool tools save custom tools.
        routines: Where the routine planning tools save routines.
        profiles: The agent profiles the routine planning tools may assign.
        custom_tools_enabled: Whether the user turned on Custom Tools.
        desktop_enabled: Whether the Desktop Control category is offered.
        invoke: Runs one operation on a connected integration.
    """

    def __init__(
        self,
        *,
        container_home: Path,
        fetch_dir: Path,
        conversations_dir: Path,
        conversation_id: Callable[[], str | None],
        publish: Publish,
        vision: VisionModel,
        memory: MemoryStore,
        custom_tools: CustomToolRegistry,
        routines: RoutineStore,
        profiles: ProfileLookup,
        custom_tools_enabled: Callable[[], bool],
        desktop_enabled: bool,
        invoke: Callable[..., Any],
    ) -> None:
        self._computer = VirtualComputer(container_home, publish=publish, vision=vision)
        self._scratchpad = Scratchpad(conversations_dir, conversation_id=conversation_id)
        self._fetch_url = make_fetch_url_tool(fetch_dir)
        self._vision = vision
        self._memory = memory
        self._custom_tools = CustomTools(custom_tools, publish=publish)
        self._custom_tools_enabled = custom_tools_enabled
        self._desktop_enabled = desktop_enabled
        self._invoke = invoke
        self._planning_tools = make_routine_tools(routines, profiles)

    @property
    def base_tools(self) -> list[Callable[..., Any]]:
        """The tools every agent gets whatever its profile grants."""
        from tools import datetime_tool

        return [
            self._scratchpad.save_to_scratchpad,
            self._scratchpad.recall_from_scratchpad,
            self._computer.send_file,
            self._computer.play_audio,
            self._computer.describe_image,
            datetime_tool,
        ]

    async def categories(self, connections: ConnectionSnapshot = ()) -> dict[str, ToolCategory]:
        """Every tool category keyed by id, each with the tools it currently grants.

        The Custom Tools category follows the current setting; integration
        categories use only the supplied snapshot. This method never performs discovery I/O.

        Args:
            connections: The integration connections a run may use.
        """
        categories = dict(_static_tool_categories(self._computer, self._memory, self._fetch_url, self._vision))
        categories["planning"] = ToolCategory(
            "planning",
            "Routine Planning",
            "Break work into tracked routines and tasks.",
            self._planning_tools,
        )
        if self._desktop_enabled:
            categories["desktop"] = _desktop_category(self._vision)
        if self._custom_tools_enabled():
            categories["custom_tools"] = _custom_tools_category(self._custom_tools)

        for connection in connections:
            if connection.kind != "integration":
                continue
            cid = f"integration:{connection.id}"
            operations = []
            for operation_id in sorted(connection.operation_grants):
                operation = operation_for_id(operation_id)
                if operation is not None:
                    operations.append(operation.public_dict())
            operations.extend(
                {"id": op.id, "title": op.title, "description": op.description}
                for op in connection.discovered_operations
                if op.id in connection.operation_grants and op.unavailable_reason is None
            )
            categories[cid] = ToolCategory(
                cid,
                connection.label or connection.slug,
                f"Tools from {connection.label or connection.slug}.",
                connection_tools(connection, invoke=self._invoke),
                connected=connection.state == "running",
                connection_id=connection.id,
                operations=tuple(operations),
            )
        return categories


def _static_tool_categories(
    computer: VirtualComputer, memory: MemoryStore, fetch_url: Callable[[str], Awaitable[str]], vision: VisionModel,
) -> dict[str, ToolCategory]:
    """The categories whose tools never change while the app runs."""
    from tools import browse_page, click, close_tab, drag, execute_javascript, fill_field, go_back, goto, make_inspect_page_tool, new_tab, press_and_hold, press_keys, read_page, save_page_content, scroll_page, select_option
    from tools import apply_text_patch, grep, install_packages, list_dir, read_file, replace_in_file, write_file

    browser_tools: list[Callable[..., Any]] = [
        goto,
        new_tab,
        close_tab,
        browse_page,
        read_page,
        click,
        press_and_hold,
        fill_field,
        press_keys,
        select_option,
        scroll_page,
        go_back,
        drag,
        make_inspect_page_tool(vision),
        execute_javascript,
        save_page_content,
    ]
    categories: dict[str, ToolCategory] = {
        "coding": ToolCategory(
            "coding",
            "Coding & Files",
            "Read, edit, and run code on the virtual computer.",
            [read_file, grep, list_dir, write_file, apply_text_patch, replace_in_file, computer.run_bash_cmd, install_packages],
        ),
        "browser": ToolCategory(
            "browser",
            "Web Browsing",
            "Drive a live browser — navigate, read, click, fill forms.",
            browser_tools,
        ),
        "webfetch": ToolCategory(
            "webfetch",
            "Web Fetch",
            "Fetch a page as clean text — no browser needed.",
            [fetch_url],
        ),
        "memory": ToolCategory(
            "memory",
            "Memory",
            "Persist and recall facts across conversations.",
            [memory.remember, memory.forget, memory.load_memory],
        ),
    }
    return categories


def _desktop_category(vision: VisionModel) -> ToolCategory:
    """The Desktop Control category.

    Its tool imports stay inside this function so the desktop modules load only
    when the desktop feature is on.
    """
    from tools import desktop_shell, make_describe_screen_tool, keyboard_press, keyboard_type, mouse_click, mouse_double_click, mouse_drag, read_screen, scroll

    desktop_tools: list[Callable[..., Any]] = [
        read_screen,
        make_describe_screen_tool(vision),
        mouse_click,
        mouse_double_click,
        mouse_drag,
        keyboard_type,
        keyboard_press,
        scroll,
        desktop_shell,
    ]
    return ToolCategory(
        "desktop",
        "Desktop Control",
        "Control a GUI desktop — mouse, keyboard, screen reading.",
        desktop_tools,
    )


def _custom_tools_category(custom_tools: CustomTools) -> ToolCategory:
    """The settings-backed Custom Tools category."""
    return ToolCategory(
        "custom_tools",
        "Custom Tools",
        "The agent can create, look up, and run reusable tools.",
        [custom_tools.create_custom_tool, custom_tools.lookup_custom_tools, custom_tools.run_custom_tool],
    )


__all__ = ["ToolCatalog", "ToolCategory"]
