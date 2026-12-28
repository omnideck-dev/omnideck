"""LoggingHook — logs model inputs and outputs using Rich panels and tables."""

from __future__ import annotations

import logging

from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from agent_core import Agent, History
from providers import ChatResponse

from ._runtime_stats import llm_runtime_stats

logger = logging.getLogger(__name__)


class LoggingHook:
    """Logs model inputs and outputs using Rich panels and tables."""

    def __init__(self, agent: Agent) -> None:
        """Initialize with the agent whose name is used in log lines."""
        self._agent_name = agent.name
        self._options = agent.options
        self._think = agent.think
        self._console = Console(stderr=True)

    async def before_model(self, history: History, iteration: int, agent_name: str) -> None:
        """Log the chat history being sent to the model."""
        if not logger.isEnabledFor(logging.DEBUG):
            return
        msg_count = len(history.messages)
        roles: dict[str, int] = {}
        for msg in history.messages:
            role = msg.get("role", "unknown")
            roles[role] = roles.get(role, 0) + 1
        role_summary = "  ".join(f"{r}: {c}" for r, c in sorted(roles.items()))

        body = Text()
        body.append(f"{msg_count}", style="bold")
        body.append(f" messages  ({role_summary})")
        if iteration == 1 and (self._options or self._think):
            parts = []
            if self._think:
                parts.append("think")
            for k, v in self._options.items():
                parts.append(f"{k}={v}")
            body.append(f"\noptions: {', '.join(parts)}", style="dim")

        self._console.print(Panel(
            body,
            title=f"[bold cyan]{self._agent_name}[/bold cyan]  before_model  iteration {iteration}",
            border_style="cyan",
            expand=False,
        ))

    async def after_model(
        self, response: ChatResponse, history: History, iteration: int, agent_name: str
    ) -> ChatResponse:
        """Log the model response and runtime stats."""
        if not logger.isEnabledFor(logging.DEBUG):
            return response

        # Build stats table if available (check raw for Ollama-specific timing)
        stats_table = None
        raw = response.raw
        if raw is not None and getattr(raw, "done", False):
            stats = llm_runtime_stats(raw)
            stats_table = Table(show_header=False, expand=False, padding=(0, 1))
            stats_table.add_column("Metric", style="bold")
            stats_table.add_column("Value", justify="right")

            total = stats.total_duration or 0
            load = stats.load_duration or 0
            prompt_count = stats.prompt_eval_count or 0
            prompt_dur = stats.prompt_eval_duration or 0
            prompt_tps = stats.prompt_tokens_per_sec or 0
            eval_count = stats.eval_count or 0
            eval_dur = stats.eval_duration or 0
            eval_tps = stats.eval_tokens_per_sec or 0

            stats_table.add_row("Total duration", f"{total:.3f}s")
            stats_table.add_row("Model load", f"{load:.3f}s")
            stats_table.add_row("Prompt tokens", f"{prompt_count}  ({prompt_dur:.3f}s, {prompt_tps:.1f} tok/s)")
            stats_table.add_row("Eval tokens", f"{eval_count}  ({eval_dur:.3f}s, {eval_tps:.1f} tok/s)")

        # Extract response content summary
        thinking_text = ""
        content_text = ""
        tool_calls_text = ""
        msg = response.message
        if msg.thinking:
            thinking = msg.thinking
            if len(thinking) > 200:
                thinking = thinking[:200] + "…"
            thinking_text = thinking
        if msg.content:
            content = msg.content
            if len(content) > 500:
                content = content[:500] + "..."
            content_text = content
        if msg.tool_calls:
            tool_calls_parts = []
            for tc in msg.tool_calls:
                arg_parts = []
                for k, v in tc.function.arguments.items():
                    v_str = str(v)
                    if len(v_str) > 120:
                        v_str = v_str[:120] + "…"
                    arg_parts.append(f"{k}={v_str}")
                tool_calls_parts.append(
                    f"{tc.function.name}({', '.join(arg_parts)})"
                )
            tool_calls_text = "\n".join(tool_calls_parts)

        # Compose output
        parts: list[RenderableType] = []
        if stats_table:
            parts.append(stats_table)
        if thinking_text:
            label = Text("Thinking: ", style="bold dim")
            label.append(thinking_text, style="dim")
            parts.append(label)
        if content_text:
            label = Text("Response: ", style="bold")
            label.append(content_text)
            parts.append(label)
        if tool_calls_text:
            label = Text("Tool calls:\n", style="bold magenta")
            label.append(tool_calls_text, style="magenta")
            parts.append(label)

        self._console.print(Panel(
            Group(*parts) if parts else Text("(empty response)", style="dim"),
            title=f"[bold yellow]{self._agent_name}[/bold yellow]  after_model  iteration {iteration}",
            border_style="yellow",
            expand=False,
        ))
        return response
