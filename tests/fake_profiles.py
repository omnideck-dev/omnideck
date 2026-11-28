"""A profile source for runtimes whose runner never reads saved profiles."""

from agents import AgentProfile


def any_profile(profile_id: str | None) -> AgentProfile:
    return AgentProfile(id=profile_id or "test", name="Test", provider="fake", model="fake-model")
