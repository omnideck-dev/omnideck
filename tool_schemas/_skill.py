"""The resolved Skill model.

A SkillRecord (the persisted form) resolves into a Skill: a prompt fragment plus
the live tool callables that its tool categories grant.
"""

from typing import Any

from pydantic import BaseModel


class Skill(BaseModel):
    """A bundle of tools and a prompt fragment, resolved from a SkillRecord or
    supplied internally by the application for an individual run.

    Attributes:
        id: Stable identifier (the SkillRecord id).
        name: Unique display name; used in load_skill() calls.
        description: One-line description shown in the skill catalog.
        prompt: Prompt fragment injected when the skill is loaded.
        tools: Tool callables this skill grants. Typed ``list[Any]`` so pydantic
            doesn't introspect each callable's signature — ``Callable[..., Any]``
            triggers ``typing.get_type_hints``, which can deadlock on the import
            lock when a tool callable is constructed mid-import.
    """

    id: str
    name: str
    description: str
    prompt: str
    tools: list[Any]

    model_config = {"arbitrary_types_allowed": True}
