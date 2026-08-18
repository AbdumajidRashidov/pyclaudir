"""Forward serious log records to the bot owner over Telegram.

A single :class:`OwnerLogHandler` on the root logger turns every
``log.error(...)`` anywhere in the codebase into an owner DM, so operator
problems surface in chat instead of only in ``docker logs``. There is one
authoritative place to change what the owner sees, rather than a notify call
scattered next to every log site.

Every DM ends with a deep link to the message that caused the error (the
one the current turn is answering), so the owner can jump straight to it.
Transient, self-healing conditions stay below ERROR (e.g. CC's own
``api_retry`` on an overloaded API) and are deliberately not forwarded.

Flooding is contained three ways: identical messages are suppressed for
``_COOLDOWN_S`` after the first; records from libraries that retry on their own
schedule are throttled per source for ``RETRIED_COOLDOWN_S`` (see
:data:`RETRIED_LOGGERS`); and the handler never forwards a record produced while
it is itself sending (reentrancy guard), so a failed send cannot cascade into
more owner DMs.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Awaitable, Callable

#: Async function that delivers one text message to the owner.
OwnerSend = Callable[[str], Awaitable[None]]

#: Returns deep-link lines for the message(s) that the current turn is
#: answering — the ones any error was, in effect, caused by. Empty when idle.
LinkProvider = Callable[[], str]

#: Owner messages longer than this are truncated — a DM, not a log dump.
_MAX_LEN = 1200

#: An identical message is suppressed for this many seconds after the first,
#: so one repeating fault can't flood the owner's DMs.
_COOLDOWN_S = 60.0

#: Telegram rejects messages longer than 4096 chars. The final DM (body plus
#: any quoted-message refs) is capped safely under that so it always delivers.
_TELEGRAM_LIMIT = 4000

#: Loggers whose ERROR records the emitting library already retries by itself.
#: PTB's Updater logs every failed ``getUpdates`` at ERROR and then retries
#: indefinitely, so one DNS blip — a host resuming from sleep, say — emits a
#: burst and the bot recovers unaided. The message-level dedup cannot contain
#: it: each record carries its own traceback, so no two texts are identical.
RETRIED_LOGGERS = frozenset({"telegram.ext.Updater"})

#: How often a throttled source may reach the owner. Long, because a single
#: failed poll needs no action — but not silent, because a fault that outlasts
#: this one really does mean the bot has gone deaf and someone must look.
RETRIED_COOLDOWN_S = 3600.0


class OwnerLogHandler(logging.Handler):
    """Root-logger handler that DMs the owner on ERROR-and-above records."""

    def __init__(
        self,
        send: OwnerSend,
        loop: asyncio.AbstractEventLoop,
        *,
        link_provider: LinkProvider | None = None,
    ) -> None:
        """:param send: delivers one message to the owner (must not raise).
        :param loop: the running event loop to schedule sends on.
        :param link_provider: supplies a link to the message that caused the
            error, appended to every DM so the owner can jump straight to it.
        """
        super().__init__(level=logging.ERROR)
        self._send = send
        self._loop = loop
        self._link_provider = link_provider
        self._last_sent: dict[str, float] = {}
        self._last_from_source: dict[str, float] = {}
        self._sending = False

    def emit(self, record: logging.LogRecord) -> None:
        """Schedule an owner DM for this record, if it clears the guards."""
        if self._sending:
            return  # a send is in flight; its own logs must not loop back
        if self._is_throttled_source(record):
            return
        text = self._with_cause_link(_format_record(record))
        if self._is_duplicate(text, record.created):
            return
        self._last_sent[text] = record.created
        try:
            self._loop.call_soon_threadsafe(self._spawn, text)
        except RuntimeError:
            pass  # loop already closed during shutdown — nothing to do

    def _is_throttled_source(self, record: logging.LogRecord) -> bool:
        """True when a self-retrying library logged again inside its cooldown.

        Keyed on the logger, not the message, because every retry carries a
        different traceback. Records from anywhere else are never delayed —
        the codebase's own errors are one-shot and actionable.
        """
        if record.name not in RETRIED_LOGGERS:
            return False
        last = self._last_from_source.get(record.name)
        if last is not None and record.created - last < RETRIED_COOLDOWN_S:
            return True
        self._last_from_source[record.name] = record.created
        return False

    def _with_cause_link(self, text: str) -> str:
        """Append a reference to the message that caused this error, if any.

        The reference is a deep link for supergroups or the sender plus quoted
        text for DMs, so it can be long — the result is capped at Telegram's
        send limit so an oversized quote can't block delivery.
        """
        if self._link_provider is None:
            return text
        refs = self._link_provider()
        combined = f"{text}\n\n{refs}" if refs else text
        if len(combined) > _TELEGRAM_LIMIT:
            combined = combined[: _TELEGRAM_LIMIT - 1].rstrip() + "…"
        return combined

    def _is_duplicate(self, text: str, now: float) -> bool:
        """True if ``text`` was already sent within the cooldown window.

        Expired entries are pruned here so the dedup map stays bounded.
        """
        self._last_sent = {
            msg: ts for msg, ts in self._last_sent.items() if now - ts < _COOLDOWN_S
        }
        return text in self._last_sent

    def _spawn(self, text: str) -> None:
        """Runs in the loop thread: launch the delivery coroutine."""
        self._loop.create_task(self._deliver(text))

    async def _deliver(self, text: str) -> None:
        """Send one owner DM, guarding against re-entrant forwarding."""
        self._sending = True
        try:
            await self._send(text)
        finally:
            self._sending = False


def _format_record(record: logging.LogRecord) -> str:
    """Render a log record as a short, HTML-escaped owner-facing message.

    The DM is sent with Telegram's HTML parse mode so the quoted message that
    caused the error renders as a real blockquote. The log text is escaped
    (after truncation, so no entity is split) so a ``<`` in a traceback can't
    be mistaken for markup and break the send.
    """
    icon = "🔴" if record.levelno >= logging.CRITICAL else "⚠️"
    body = f"{icon} {record.levelname} — {record.name}\n{record.getMessage()}"
    if record.exc_info:
        body = f"{body}\n\n{logging.Formatter().formatException(record.exc_info)}"
    if len(body) > _MAX_LEN:
        body = body[:_MAX_LEN].rstrip() + "…"
    return html.escape(body)


def to_plain_text(html_text: str) -> str:
    """Strip HTML tags and unescape entities. The plain-text fallback when a
    formatted owner DM fails to send as HTML (e.g. the length cap cut a tag)."""
    return html.unescape(re.sub(r"<[^>]+>", "", html_text))


def attach_owner_log_notifier(
    send: OwnerSend,
    loop: asyncio.AbstractEventLoop,
    *,
    link_provider: LinkProvider | None = None,
) -> OwnerLogHandler:
    """Install an :class:`OwnerLogHandler` on the root logger and return it."""
    handler = OwnerLogHandler(send, loop, link_provider=link_provider)
    logging.getLogger().addHandler(handler)
    return handler
