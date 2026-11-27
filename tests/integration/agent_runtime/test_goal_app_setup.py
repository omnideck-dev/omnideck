"""The application serves goals from the chats' folders through its goal route."""

import json

from aiohttp.test_utils import make_mocked_request

from server import create_app
from settings import save_settings


async def test_app_serves_a_chats_goal_from_the_conversation_folders(harness):
    save_settings({"goals_enabled": True})
    goal = harness.goal("chat", "Plan the trip")
    app = create_app()
    path = "/api/conversations/sessions/chat/goal"
    match = await app.router.resolve(make_mocked_request("GET", path, app=app))
    response = await match.handler(make_mocked_request("GET", path, app=app, match_info=dict(match)))
    body = json.dumps(json.loads(response.body))
    assert goal.id in body
    assert "Plan the trip" in body
