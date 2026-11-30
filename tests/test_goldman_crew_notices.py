"""Goldman's notices go to Liran's Crew panel, not Telegram (2026-11-30)."""
from datetime import datetime
from unittest.mock import MagicMock

from goldman.bot import tools
from goldman.bot.tools import crew_session_id, execute_tool


def _patch(monkeypatch):
    sent = {}

    class FakeNotifier:
        def __init__(self, token, chat_id):
            sent["telegram"] = True

        def send_message(self, text, parse_mode="HTML"):
            return True

    fake_sess = MagicMock(session_id=crew_session_id(datetime(2026, 11, 30)))
    bot_sessions = MagicMock()
    bot_sessions.get_or_create.return_value = fake_sess
    turns = MagicMock()
    ents = MagicMock()
    ents.get_by_slug.return_value = MagicMock(id="ent-seo")
    monkeypatch.setattr("tg_notify.notifier.TelegramNotifier", FakeNotifier)
    monkeypatch.setattr("goldman_db.bot_sessions.BotSessionRepository", lambda conn: bot_sessions)
    monkeypatch.setattr("goldman_db.conversation_turns.ConversationTurnRepository", lambda conn: turns)
    monkeypatch.setattr("goldman_db.entities.EntityRepository", lambda conn: ents)
    return sent, bot_sessions, turns


def test_notice_is_recorded_for_crew_and_not_texted(monkeypatch):
    monkeypatch.delenv("GOLDMAN_NOTIFY_CHANNEL", raising=False)
    monkeypatch.setenv("GOLDMAN_TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("GOLDMAN_TELEGRAM_CHAT_ID", "1")
    sent, bot_sessions, turns = _patch(monkeypatch)

    out = execute_tool(ctx=MagicMock(), name="notify_liran", arguments={"text": "INV-22 is ready", "entity": "seo"})

    assert "crew panel" in out.lower()
    assert "telegram" not in sent
    kwargs = turns.insert.call_args.kwargs
    assert kwargs["front_door"] == "claude_code" and kwargs["role"] == "assistant"
    assert kwargs["text"] == "[notice] INV-22 is ready"
    assert kwargs["session_id"].startswith("claude_code-claude-ai-crew-")
    bot_sessions.set_current_entity.assert_called_once_with("claude_code", "claude-ai-crew", "seo")


def test_crew_session_matches_the_panels_ask_goldman_thread():
    # ask_goldman builds f"{front_door}-{channel_id}-{date}" with channel "claude-ai-crew"
    assert crew_session_id(datetime(2026, 11, 30)) == "claude_code-claude-ai-crew-20261130"


def test_telegram_path_still_available_by_switch(monkeypatch):
    monkeypatch.setenv("GOLDMAN_NOTIFY_CHANNEL", "telegram")
    monkeypatch.setenv("GOLDMAN_TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("GOLDMAN_TELEGRAM_CHAT_ID", "1")
    sent, _, _ = _patch(monkeypatch)
    execute_tool(ctx=MagicMock(), name="notify_liran", arguments={"text": "hi"})
    assert sent.get("telegram") is True


def test_crew_notices_reads_newer_notices_oldest_first():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = [("1", "[notice] First", datetime(2026, 11, 30, 9)), ("2", "[notice] Second", datetime(2026, 11, 30, 10))]
    rows = tools.crew_notices(conn, "2026-11-30T08:00:00Z")
    assert [r["text"] for r in rows] == ["First", "Second"]  # tag removed for the panel
    sql, params = cur.execute.call_args.args
    assert params[0] == "claude_code" and params[1] == "claude_code-claude-ai-crew-%"
    assert params[3] == "[notice] " and params[4] == "2026-11-30T08:00:00Z"
