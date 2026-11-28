"""Telegram push notifications for routine runs."""

from unittest.mock import AsyncMock, patch

from routines import TelegramNotifier
from settings import NotificationsConfig


def _notifier(token: str = "tok", chat_id: str = "42", **config) -> TelegramNotifier:
    return TelegramNotifier(NotificationsConfig(**config), token=token, chat_id=chat_id)


def _client(post: AsyncMock) -> AsyncMock:
    client = AsyncMock()
    client.post = post
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _ok_post() -> AsyncMock:
    response = AsyncMock()
    response.status_code = 200
    return AsyncMock(return_value=response)


def test_notifier_is_enabled_with_a_token_and_chat_id():
    assert _notifier().enabled


def test_notifier_is_disabled_without_a_token():
    assert not _notifier(token="").enabled


def test_notifier_is_disabled_without_a_chat_id():
    assert not _notifier(chat_id="").enabled


async def test_send_on_a_disabled_notifier_does_nothing():
    post = _ok_post()
    with patch("httpx.AsyncClient", return_value=_client(post)):
        await _notifier(token="").send("hello")
    post.assert_not_called()


async def test_send_posts_the_message_to_the_chat():
    post = _ok_post()
    with patch("httpx.AsyncClient", return_value=_client(post)):
        await _notifier().send("test message")
    post.assert_called_once()
    assert "/sendMessage" in post.call_args[0][0]
    assert post.call_args[1]["json"] == {"chat_id": "42", "text": "test message"}


async def test_send_posts_each_attachment(tmp_path):
    report = tmp_path / "report.pdf"
    report.write_bytes(b"fake pdf content")
    post = _ok_post()
    with patch("httpx.AsyncClient", return_value=_client(post)):
        await _notifier().send("msg", attachments=[report])
    assert post.call_count == 2
    assert "/sendDocument" in post.call_args_list[1][0][0]


async def test_send_skips_attachments_over_the_size_limit(tmp_path):
    huge = tmp_path / "huge.bin"
    huge.write_bytes(b"x" * 100)
    post = _ok_post()
    with patch("httpx.AsyncClient", return_value=_client(post)):
        await _notifier(max_attachment_size_mb=0).send("msg", attachments=[huge])
    assert post.call_count == 1


async def test_send_does_not_raise_when_telegram_is_unreachable():
    post = AsyncMock(side_effect=ConnectionError("offline"))
    with patch("httpx.AsyncClient", return_value=_client(post)):
        await _notifier().send("test")
