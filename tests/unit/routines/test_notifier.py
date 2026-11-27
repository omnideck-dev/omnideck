"""Telegram push notifications for routine runs."""

import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from routines import TelegramNotifier


def _make_config(**overrides):
    """Build a minimal NotificationsConfig-like object."""
    from settings import NotificationsConfig

    return NotificationsConfig(**overrides)


@pytest.mark.unit
class TestTelegramNotifier:
    """Test TelegramNotifier init and send behavior."""

    def test_enables_when_env_vars_present(self):
        """Notifier is enabled when both env vars are set."""
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "123"}):
            notifier = TelegramNotifier(_make_config())
            assert notifier.enabled

    async def test_send_noop_when_disabled(self):
        """Sending on a disabled notifier is a silent no-op."""
        with patch.dict(os.environ, {}, clear=True):
            notifier = TelegramNotifier(_make_config())
            # Should not raise
            await notifier.send("hello")

    async def test_send_calls_telegram_api(self):
        """Sends a message via the Telegram Bot API."""
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "42"}):
            notifier = TelegramNotifier(_make_config())

        mock_response = AsyncMock()
        mock_response.status_code = 200

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.send("test message")

            mock_client.post.assert_called_once()
            call_args = mock_client.post.call_args
            assert "/sendMessage" in call_args[0][0]
            assert call_args[1]["json"]["chat_id"] == "42"
            assert call_args[1]["json"]["text"] == "test message"

    async def test_send_document(self, tmp_path):
        """Sends a file attachment via sendDocument."""
        test_file = tmp_path / "report.pdf"
        test_file.write_bytes(b"fake pdf content")

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "42"}):
            notifier = TelegramNotifier(_make_config())

        mock_response = AsyncMock()
        mock_response.status_code = 200

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.send("msg", attachments=[test_file])

            assert mock_client.post.call_count == 2
            send_doc_call = mock_client.post.call_args_list[1]
            assert "/sendDocument" in send_doc_call[0][0]

    async def test_skips_large_files(self, tmp_path):
        """Files exceeding max_attachment_size_mb are skipped."""
        test_file = tmp_path / "huge.bin"
        test_file.write_bytes(b"x" * 100)

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "42"}):
            # Set max to 0 MB so the 100-byte file exceeds it
            notifier = TelegramNotifier(_make_config(max_attachment_size_mb=0))

        mock_response = AsyncMock()
        mock_response.status_code = 200

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.send("msg", attachments=[test_file])

            # Only sendMessage, no sendDocument
            assert mock_client.post.call_count == 1

    async def test_send_does_not_raise_on_error(self):
        """Errors in send are logged, never raised."""
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "42"}):
            notifier = TelegramNotifier(_make_config())

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post.side_effect = ConnectionError("offline")
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            # Should not raise
            await notifier.send("test")
