"""The stores the server builds once and every route reads from the application."""

from aiohttp import web

from agents import AgentProfileStore
from artifacts import ArtifactStore
from conversations import ConversationFiles
from routines import RoutineStore
from settings import SettingsFile
from skills import SkillStore

SETTINGS_KEY: web.AppKey[SettingsFile] = web.AppKey("settings", SettingsFile)
PROFILES_KEY: web.AppKey[AgentProfileStore] = web.AppKey("profiles", AgentProfileStore)
SKILLS_KEY: web.AppKey[SkillStore] = web.AppKey("skills", SkillStore)
CONVERSATION_FILES_KEY: web.AppKey[ConversationFiles] = web.AppKey("conversation_files", ConversationFiles)
ARTIFACTS_KEY: web.AppKey[ArtifactStore] = web.AppKey("artifacts", ArtifactStore)
ROUTINE_STORE_KEY: web.AppKey[RoutineStore] = web.AppKey("routine_store", RoutineStore)


__all__ = [
    "ARTIFACTS_KEY",
    "CONVERSATION_FILES_KEY",
    "PROFILES_KEY",
    "ROUTINE_STORE_KEY",
    "SETTINGS_KEY",
    "SKILLS_KEY",
]
