"""The chat agent calls tools from an account connected in settings."""

from playwright.sync_api import Page, expect

from tests.e2e._protocol import model_script, model_tool
from tests.e2e._runtime import agent_profile, delete_conversation, resume
from tests.e2e.pages import AgentsPage, ChatView, SettingsPage

_LABEL = "Agent account fixture"


def _connect_account(page: Page, remote_service: dict) -> str:
    tab = SettingsPage(page).goto_integrations().integrations
    flow = tab.open_add_flow()
    flow.pick_provider("mcp").next_()
    page.get_by_label("Connection name", exact=True).fill(_LABEL)
    page.get_by_label("Server URL", exact=True).fill(remote_service["endpoint"])
    with page.expect_popup(timeout=20_000) as opened:
        page.get_by_role("button", name="Connect", exact=True).click()
    popup = opened.value
    popup.get_by_role("button", name="Allow test access").click()
    expect(flow.tools_heading).to_be_visible(timeout=20_000)
    tab.tool_checkbox("mcp.read_value").click()
    tab.tool_checkbox("mcp.write_value").click()
    flow.next_()
    flow.done.click()
    popup.close()
    connections = page.request.get("/api/integrations").json()["connections"]
    integration_id = next(item["id"] for item in connections if item["label"] == _LABEL)
    expect(tab.row(integration_id)).to_be_visible()
    return integration_id


def _account_tool_names(page: Page, integration_id: str) -> dict[str, str]:
    categories = page.request.get("/api/tool-categories").json()
    category = next(item for item in categories if item["id"] == f"integration:{integration_id}")
    return {
        operation: next(name for name in category["tools"] if name.startswith(f"mcp_{operation}_"))
        for operation in ("read_value", "write_value")
    }


def test_agent_calls_connected_account_tools_in_chat(page: Page, remote_service: dict) -> None:
    integration_id = None
    conversation_id = None
    captured: dict = {}
    page.on("request", lambda request: captured.update(request.post_data_json)
            if request.method == "POST" and request.url.endswith("/api/chat") else None)
    try:
        with agent_profile(skills=[], allow_spawn=False) as profile:
            integration_id = _connect_account(page, remote_service)

            agents = AgentsPage(page).goto()
            agents.profiles.select(profile["id"])
            agents.builder.tools.add("Integrations", _LABEL)
            agents.builder.save()
            expect(page.get_by_test_id("agent-detail").get_by_role("status")).to_have_text("Changes saved")

            tools = _account_tool_names(page, integration_id)
            chat = ChatView(page).goto().new_conversation()
            page.get_by_label("Agent profile").click()
            page.get_by_role("option", name=profile["name"], exact=True).click()
            chat.send(model_script(
                {"tool_calls": [model_tool(tools["write_value"], value="blue")]},
                {"tool_calls": [model_tool(tools["read_value"])]},
                {"content": "The account value was saved and read back."},
            )).wait_streaming()
            conversation_id = captured["conversation_id"]

            message = page.get_by_test_id("message-assistant").last
            expect(message.get_by_test_id("entry-content")).to_contain_text("The account value was saved and read back.")
            toggle = message.get_by_test_id("activity-toggle")
            expect(toggle).to_contain_text("2 tools")
            toggle.click()
            panel = message.get_by_test_id("activity-panel")
            expect(panel).to_contain_text(tools["write_value"])
            expect(panel).to_contain_text('value="blue"')
            expect(panel).to_contain_text(tools["read_value"])

            calls = [(call["name"], call.get("arguments") or {}) for call in remote_service["calls"]]
            assert calls == [("write_value", {"value": "blue"}), ("read_value", {})]
            results = {
                event["tool_name"]: event["content"]
                for event in resume(conversation_id)["events"]
                if event["type"] == "tool_result"
            }
            assert "fixture value" in results[tools["write_value"]]
            assert "fixture value" in results[tools["read_value"]]
    finally:
        if conversation_id:
            delete_conversation(conversation_id)
        if integration_id:
            page.request.delete(f"/api/integrations/{integration_id}")
