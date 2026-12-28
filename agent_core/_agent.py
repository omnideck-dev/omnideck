"""Execution configuration for an agent, independent of saved profiles."""

from typing import Any

from pydantic import BaseModel

from providers import ModelInfo


class Agent(BaseModel):
    """Represents the configuration for a generic agent.

    Attributes:
        name: The agent's name.
        instruction: The root prompt or instruction for the agent.
        model: The model name to use.
        options: Model options passed to the provider (temperature, top_p, etc.).
        think: Whether the model should think. Not all models support thinking.
        model_info: What the model accepts, looked up once when the run starts.
    """

    name: str
    instruction: str
    provider: str
    model: str
    options: dict[str, Any]
    think: bool = False
    model_info: ModelInfo | None = None
