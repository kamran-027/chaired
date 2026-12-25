from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta, timezone

import httpx

from src.models import MatchedListing

logger = logging.getLogger(__name__)

MAX_TELEGRAM_LEN = 4000  # Telegram limit is 4096 chars

HEADREST_LABELS = {
    "confirmed": "✅ Confirmed",
    "likely": "🟡 Likely (verify photo)",
    "unknown": "❓ Unknown — check photo",
    "missing": "❌ No headrest",
}

FIT_LABELS = {
    "good": "✅ Good for 6'1\"",
    "check_photo": "❓ Check photo for 6'1\"",
    "poor": "⚠️ Tight/short for 6'1\"",
}


def format_digest_messages(matches: list[MatchedListing]) -> list[str]:
    """Render ranked matched listings into one or more Telegram HTML messages."""
    if not matches:
        return []

    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    date_label = ist_now.strftime("%d %b %Y")
    count = len(matches)
    plural = "match" if count == 1 else "matches"

    header = (
        f"🪑 <b>Navi Mumbai Chair Digest — {html.escape(date_label)}</b>\n"
        f"Found <b>{count} new {plural}</b> matching your criteria:\n"
    )

    cards: list[str] = []
    for idx, match in enumerate(matches, start=1):
        ev = match.evaluation
        lst = match.listing
        fr = match.filter_result

        title = html.escape(lst.title[:120])
        price = html.escape(ev.price_display)
        area = html.escape(ev.area)
        core_tag = " ⭐" if fr.is_core_area else ""
        headrest = HEADREST_LABELS.get(ev.headrest_status, html.escape(ev.headrest_status))
        fit = FIT_LABELS.get(ev.fit_6ft1, html.escape(ev.fit_6ft1))
        reasoning = html.escape(ev.reasoning.strip())
        link = html.escape(lst.url, quote=True)
        source_label = html.escape(lst.source)

        brand_line = f" • <b>Brand:</b> {html.escape(ev.brand)}" if ev.brand else ""
        neg_line = (
            f"\n💡 <i>Negotiation:</i> {html.escape(ev.negotiation_tip.strip())}"
            if ev.negotiation_tip
            else ""
        )

        card = (
            f"\n<b>#{idx} [{ev.score}/100] {title}</b>\n"
            f"💰 {price} • 📍 {area}{core_tag}{brand_line}\n"
            f"Headrest: {headrest} | {fit}\n"
            f"{reasoning}{neg_line}\n"
            f"🔗 <a href=\"{link}\">View listing</a> ({source_label})\n"
        )
        cards.append(card)

    messages: list[str] = []
    current = header
    for card in cards:
        if len(current) + len(card) > MAX_TELEGRAM_LEN:
            messages.append(current.strip())
            current = card
        else:
            current += card
    if current.strip():
        messages.append(current.strip())

    return messages


class TelegramNotifier:
    """Sends ranked HTML digests to Telegram. Completely silent when there are zero matches."""

    def __init__(self, bot_token: str, chat_id: str, timeout_seconds: float = 15.0) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout_seconds = timeout_seconds

    def send_digest(self, matches: list[MatchedListing]) -> bool:
        """
        Returns True if message(s) were sent (or skipped silently on 0 matches),
        False if sending failed.
        """
        if not matches:
            logger.info("No new matching chairs today — staying silent on Telegram.")
            return True

        if not self.bot_token or not self.chat_id:
            logger.error("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing; cannot send digest.")
            return False

        messages = format_digest_messages(matches)
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"

        all_ok = True
        with httpx.Client(timeout=self.timeout_seconds) as client:
            for msg in messages:
                payload = {
                    "chat_id": self.chat_id,
                    "text": msg,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": False,
                }
                try:
                    resp = client.post(url, json=payload)
                    resp.raise_for_status()
                except Exception as exc:
                    logger.error("Failed to send Telegram message: %s", exc)
                    all_ok = False

        if all_ok:
            logger.info("Sent %d Telegram digest message(s) for %d match(es).", len(messages), len(matches))
        return all_ok
