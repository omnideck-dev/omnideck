"""The browser takeover WebSocket, driven against the real Browser runtime over a fake Playwright driver.

A human's pointer and keyboard primitives must reach the page as the CDP
Input calls Chromium expects; frames must reach the client with the geometry
it needs to map clicks back; and a cross-site page must not open the socket.
"""

from __future__ import annotations

import asyncio
import base64
import struct
from contextlib import asynccontextmanager

import aiohttp
import pytest

from tests.unit.server.fake_playwright import FakeCDPSession, eventually, install_fake_playwright

pytestmark = pytest.mark.unit

FRAME_HEADER = struct.Struct(">iffff")


@pytest.fixture
def playwright(monkeypatch):
    return install_fake_playwright(monkeypatch)


@pytest.fixture
async def server(start_server, playwright):
    client = await start_server()
    return client, playwright


async def _json(ws, kind: str) -> dict:
    async with asyncio.timeout(2):
        while True:
            message = await ws.receive()
            if message.type is aiohttp.WSMsgType.TEXT and message.json()["type"] == kind:
                return message.json()


@asynccontextmanager
async def _takeover(server):
    """Take over the user's Browser and yield its first page and that page's DevTools session."""
    client, playwright = server
    async with client.ws_connect("/api/browser/control?scope=user") as ws:
        await ws.send_json({"type": "select", "tab_id": 1})
        await _json(ws, "nav")
        (page,) = playwright.contexts[-1].pages
        yield ws, page, page.cdp_sessions[-1]


async def _dispatched(server, *messages: dict, expected: int | None = None) -> list[tuple[str, dict]]:
    """Input calls the page received for these messages, in order."""
    count = len(messages) if expected is None else expected
    async with _takeover(server) as (ws, _page, cdp):
        for message in messages:
            await ws.send_json(message)
        await eventually(lambda: len(cdp.inputs()) >= count)
        return cdp.inputs()


async def _one(server, message: dict) -> tuple[str, dict]:
    (call,) = await _dispatched(server, message)
    return call



async def _handshake(client, origin: str | None) -> int:
    headers = {"Origin": origin} if origin is not None else {}
    try:
        async with client.ws_connect("/api/browser/control?scope=user", headers=headers):
            return 101
    except aiohttp.WSServerHandshakeError as exc:
        return exc.status


async def test_origin_check_compares_host_and_port_not_scheme(server):
    client, _playwright = server
    host = client.make_url("").authority
    assert await _handshake(client, None) == 101
    assert await _handshake(client, f"http://{host}") == 101
    assert await _handshake(client, f"https://{host}") == 101
    assert await _handshake(client, "http://evil.com") == 403
    assert await _handshake(client, f"http://{client.make_url('').host}:1") == 403


async def test_conversation_without_a_browser_reports_no_active_browser(server):
    client, _playwright = server
    async with client.ws_connect("/api/browser/control?conversation_id=chat") as ws:
        assert (await ws.receive_json()) == {"type": "error", "reason": "no_active_browser"}


async def test_selecting_a_gone_tab_reports_tab_gone(server):
    client, _playwright = server
    async with client.ws_connect("/api/browser/control?scope=user") as ws:
        await ws.send_json({"type": "select", "tab_id": 99})
        assert await _json(ws, "tab_gone") == {"type": "tab_gone", "tab_id": 99}



async def test_a_tab_opened_while_the_tab_list_is_being_sent_still_reaches_the_client(server):
    async with _takeover(server) as (ws, page, _cdp):
        await _json(ws, "tabs")
        page.title_gate.clear()
        page.title_requested.clear()
        await ws.send_json({"type": "new_tab"})
        await page.title_requested.wait()
        await ws.send_json({"type": "new_tab"})
        await eventually(lambda: len(page.context.pages) == 3)
        page.title_gate.set()
        async with asyncio.timeout(2):
            while len((await _json(ws, "tabs"))["tabs"]) < 3:
                pass


async def test_mousedown(server):
    method, params = await _one(server, {"type": "mousedown", "x": 10, "y": 20, "button": "left",
                                         "buttons": 1, "clickCount": 2, "mods": 2})
    assert method == "Input.dispatchMouseEvent"
    assert params == {"type": "mousePressed", "x": 10, "y": 20, "button": "left",
                      "buttons": 1, "clickCount": 2, "modifiers": 2}


async def test_mousemove_has_zero_clickcount(server):
    _, params = await _one(server, {"type": "mousemove", "x": 1, "y": 2, "clickCount": 3})
    assert params["type"] == "mouseMoved"
    assert params["clickCount"] == 0


async def test_wheel(server):
    method, params = await _one(server, {"type": "wheel", "x": 5, "y": 6, "dx": 10, "dy": -20, "mods": 8})
    assert method == "Input.dispatchMouseEvent"
    assert params == {"type": "mouseWheel", "x": 5, "y": 6, "deltaX": 10, "deltaY": -20, "modifiers": 8}


@pytest.mark.parametrize("kind", ["text", "paste"])
async def test_text_and_paste_use_insert_text(server, kind):
    assert await _one(server, {"type": kind, "text": "hi"}) == ("Input.insertText", {"text": "hi"})


async def test_unknown_and_empty_primitives_are_ignored(server):
    calls = await _dispatched(server, {"type": "bogus"}, {}, {"type": "text", "text": ""},
                              {"type": "text", "text": "after"}, expected=1)
    assert calls == [("Input.insertText", {"text": "after"})]


async def test_named_key_maps_virtual_key_code_and_enter_carries_text(server):
    method, params = await _one(server, {"type": "keydown", "key": "Enter", "code": "Enter"})
    assert method == "Input.dispatchKeyEvent"
    assert params["type"] == "keyDown"
    assert params["windowsVirtualKeyCode"] == 13
    assert params["text"] == "\r"


async def test_printable_keydown_carries_its_own_text(server):
    _, params = await _one(server, {"type": "keydown", "key": "a", "code": "KeyA"})
    assert params["text"] == "a"
    assert params["unmodifiedText"] == "a"
    assert params["windowsVirtualKeyCode"] == ord("A")


async def test_shifted_letter_reports_unshifted_text(server):
    _, params = await _one(server, {"type": "keydown", "key": "A", "code": "KeyA", "mods": 8})
    assert params["text"] == "A"
    assert params["unmodifiedText"] == "a"


async def test_modifier_chord_sends_raw_keydown_without_text(server):
    _, params = await _one(server, {"type": "keydown", "key": "a", "code": "KeyA", "mods": 2})
    assert params["type"] == "rawKeyDown"
    assert "text" not in params
    assert params["windowsVirtualKeyCode"] == ord("A")


async def test_keyup_carries_key_code_but_no_text(server):
    _, params = await _one(server, {"type": "keyup", "key": "a"})
    assert params["type"] == "keyUp"
    assert params["windowsVirtualKeyCode"] == ord("A")
    assert "text" not in params


@pytest.mark.parametrize("key,code", [
    ("7", ord("7")), ("Escape", 27), ("F5", 116), ("/", 191), ("Unrecognised", 0),
])
async def test_virtual_key_covers_digits_named_keys_and_punctuation(server, key, code):
    _, params = await _one(server, {"type": "keyup", "key": key})
    assert params["windowsVirtualKeyCode"] == code


async def test_coordinates_and_counts_are_coerced_from_the_wire(server):
    _, params = await _one(server, {"type": "mousedown", "x": "12.5", "y": None,
                                    "buttons": "3", "clickCount": 2.9, "mods": None})
    assert (params["x"], params["y"]) == (12.5, 0.0)
    assert params["buttons"] == 3
    assert params["clickCount"] == 2
    assert params["modifiers"] == 0


@pytest.mark.parametrize("x,y", [("1); alert(1); (", "nope"), ("NaN", "Infinity")])
async def test_unusable_coordinates_become_zero(server, x, y):
    _, params = await _one(server, {"type": "mousedown", "x": x, "y": y})
    assert (params["x"], params["y"]) == (0.0, 0.0)


async def test_missing_fields_use_defaults(server):
    _, params = await _one(server, {"type": "mousedown"})
    assert params == {"type": "mousePressed", "x": 0.0, "y": 0.0, "button": "left",
                      "buttons": 0, "clickCount": 1, "modifiers": 0}



async def _read_so_far(ws, cdp: FakeCDPSession) -> None:
    """Return once the socket loop has read every message sent before this call.

    A resize is handled in the read loop itself and restarts the screencast at
    a new width, so its restart proves the earlier messages were read.
    """
    restarts = [params for method, params in cdp.calls if method == "Page.startScreencast" and "maxWidth" in params]
    width = 100 * (len(restarts) + 1)
    await ws.send_json({"type": "resize", "width": width})
    await eventually(lambda: ("Page.startScreencast", {"format": "jpeg", "quality": 60, "everyNthFrame": 1,
                                                       "maxWidth": width}) in cdp.calls)


async def _queued(server, *messages: dict, expected: int) -> list[dict]:
    """Input params after the pump was held while every message was read."""
    async with _takeover(server) as (ws, _page, cdp):
        await ws.send_json({"type": "mousedown", "x": 0})
        await eventually(lambda: len(cdp.inputs()) == 1)
        cdp.input_gate.clear()
        await ws.send_json({"type": "keydown", "key": "Shift"})
        await eventually(lambda: cdp.held_inputs == 1)
        for message in messages:
            await ws.send_json(message)
        await _read_so_far(ws, cdp)
        cdp.input_gate.set()
        await eventually(lambda: len(cdp.inputs()) >= expected + 2)
        return [params for _method, params in cdp.inputs()[2:]]


async def test_a_run_of_pointer_moves_collapses_to_the_newest(server):
    moves = [{"type": "mousemove", "x": x, "y": 0} for x in (1, 2, 3)]
    params = await _queued(server, *moves, expected=1)
    assert [(p["type"], p["x"]) for p in params] == [("mouseMoved", 3)]


async def test_collapsed_wheel_ticks_scroll_the_same_distance(server):
    params = await _queued(server, {"type": "wheel", "dx": 1, "dy": 10}, {"type": "wheel", "dx": 2, "dy": 20}, expected=1)
    assert [(p["deltaX"], p["deltaY"]) for p in params] == [(3, 30)]


async def test_discrete_events_keep_their_order_and_split_move_runs(server):
    params = await _queued(
        server,
        {"type": "mousemove", "x": 1}, {"type": "mousedown", "x": 1}, {"type": "mouseup", "x": 1},
        {"type": "mousedown", "x": 1}, {"type": "mousemove", "x": 9},
        expected=5,
    )
    assert [(p["type"], p["x"]) for p in params] == [
        ("mouseMoved", 1), ("mousePressed", 1), ("mouseReleased", 1), ("mousePressed", 1), ("mouseMoved", 9),
    ]



async def _frame(server, params: dict) -> tuple[tuple, FakeCDPSession]:
    async with _takeover(server) as (ws, _page, cdp):
        cdp.handlers["Page.screencastFrame"]({"data": base64.b64encode(b"jpeg").decode(), **params})
        async with asyncio.timeout(2):
            while (message := await ws.receive()).type is not aiohttp.WSMsgType.BINARY:
                pass
        header, image = message.data[:FRAME_HEADER.size], message.data[FRAME_HEADER.size:]
        assert image == b"jpeg"
        await eventually(lambda: any(m == "Page.screencastFrameAck" for m, _ in cdp.calls))
        return FRAME_HEADER.unpack(header), cdp


async def test_frame_header_carries_tab_id_and_geometry_and_the_frame_is_acked(server):
    header, cdp = await _frame(server, {"sessionId": 7, "metadata": {
        "deviceWidth": 1440, "deviceHeight": 900, "pageScaleFactor": 2, "offsetTop": 56,
    }})
    assert header == (1, 1440.0, 900.0, 2.0, 56.0)
    assert ("Page.screencastFrameAck", {"sessionId": 7}) in cdp.calls


@pytest.mark.parametrize("metadata", [{}, {"pageScaleFactor": 0}])
async def test_frame_page_scale_defaults_to_one(server, metadata):
    header, _cdp = await _frame(server, {"sessionId": 1, "metadata": metadata})
    assert header[3] == 1.0



class Chooser:
    """A Playwright file chooser, whose ``is_multiple`` is a property in some versions and a method in others."""

    def __init__(self, is_multiple) -> None:
        if is_multiple is not None:
            self.is_multiple = is_multiple
        self.files = asyncio.Future()

    async def set_files(self, payloads) -> None:
        self.files.set_result(payloads)


@pytest.mark.parametrize("is_multiple,expected", [
    (True, True), (False, False), (lambda: True, True), (None, False),
])
async def test_page_file_dialog_during_takeover_asks_the_host(server, is_multiple, expected):
    async with _takeover(server) as (ws, page, cdp):
        await ws.send_json({"type": "engage", "on": True})
        await _read_so_far(ws, cdp)
        page.emit("filechooser", Chooser(is_multiple))
        assert await _json(ws, "filechooser") == {"type": "filechooser", "multiple": expected}


async def test_host_files_fill_the_page_dialog_with_defaults_and_skip_empty_ones(server):
    async with _takeover(server) as (ws, page, cdp):
        await ws.send_json({"type": "engage", "on": True})
        await _read_so_far(ws, cdp)
        chooser = Chooser(False)
        page.emit("filechooser", chooser)
        await _json(ws, "filechooser")
        await ws.send_json({"type": "file", "files": [
            {"name": "a.txt", "mime": "text/plain", "data": "QQ=="},
            {"data": "QQ=="},
            {"name": "no-data.txt"},
            {"data": ""},
        ]})
        payloads = await asyncio.wait_for(chooser.files, 2)
    assert payloads == [
        {"name": "a.txt", "mimeType": "text/plain", "buffer": b"A"},
        {"name": "file", "mimeType": "application/octet-stream", "buffer": b"A"},
    ]


async def test_file_dialog_is_left_to_the_agent_when_not_engaged(server):
    async with _takeover(server) as (ws, page, cdp):
        assert page.listeners["filechooser"] == []
        await ws.send_json({"type": "engage", "on": False})
        await _read_so_far(ws, cdp)
        assert page.listeners["filechooser"] == []
