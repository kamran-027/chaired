from __future__ import annotations

import argparse
import logging
import sys
import time

from src.config import Settings, load_settings
from src.evaluator import LLMEvaluator
from src.filters import run_deterministic_filter
from src.models import Listing, MatchedListing
from src.notifier import TelegramNotifier, format_digest_messages
from src.sources.base import ListingSource
from src.sources.olx import OlxSource
from src.sources.reddit import RedditSource
from src.sources.web_search import WebSearchSource
from src.storage import SeenStore

logger = logging.getLogger("chaired")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def build_sources(settings: Settings) -> list[ListingSource]:
    sources: list[ListingSource] = []
    if settings.enable_web_search:
        sources.append(
            WebSearchSource(
                api_key=settings.web_search_api_key,
                provider=settings.web_search_provider,
                days=settings.web_search_days,
            )
        )
    if settings.enable_reddit:
        sources.append(
            RedditSource(
                subreddits=settings.subreddit_list,
                user_agent=settings.user_agent,
                lookback_hours=settings.lookback_hours,
            )
        )
    if settings.enable_olx:
        sources.append(
            OlxSource(
                user_agent=settings.user_agent,
                lookback_hours=settings.lookback_hours,
            )
        )
    return sources


def compute_rank_score(match: MatchedListing) -> int:
    score = match.evaluation.score
    if match.filter_result.is_core_area:
        score += 5
    if match.filter_result.preferred_brand:
        score += 3
    if (
        match.filter_result.detected_price_inr is not None
        and match.filter_result.detected_price_inr <= 3000
    ):
        score += 3
    return score


def run_pipeline(
    settings: Settings,
    dry_run: bool = False,
    persist: bool = True,
) -> int:
    """Execute one full scan-filter-evaluate-notify cycle. Returns process exit code."""
    store = SeenStore(settings.db_path) if persist else None
    sources = build_sources(settings)

    if not sources:
        logger.warning("No sources enabled. Check ENABLE_REDDIT / ENABLE_OLX.")
        return 0

    all_listings: list[Listing] = []
    for source in sources:
        try:
            fetched = source.fetch()
            all_listings.extend(fetched)
        except Exception as exc:
            logger.exception("Unexpected error in source '%s': %s", source.name, exc)

    logger.info("Total fetched listings across sources: %d", len(all_listings))

    new_count = 0
    filtered_out = 0
    candidates: list[tuple[Listing, object]] = []

    for listing in all_listings:
        if store and store.has_seen(listing):
            continue
        new_count += 1

        fr = run_deterministic_filter(
            listing,
            target_budget_inr=settings.target_budget_inr,
            max_negotiable_inr=settings.max_negotiable_inr,
        )
        if not fr.passed:
            filtered_out += 1
            logger.debug("Filtered out %s (%s): %s", listing.id, fr.reason, listing.title)
            if store and not dry_run:
                store.record(listing, decision="rejected_filter", reason=fr.reason)
            continue

        candidates.append((listing, fr))

    logger.info(
        "New listings: %d | Rejected by deterministic filter: %d | Sent to LLM: %d",
        new_count,
        filtered_out,
        len(candidates),
    )

    if not candidates:
        logger.info("No candidates survived deterministic filtering — staying silent.")
        if store:
            store.close()
        return 0

    if not settings.llm_api_key:
        if dry_run:
            logger.warning(
                "LLM_API_KEY not set (dry-run mode). Listing %d deterministic survivor(s):",
                len(candidates),
            )
            for listing, fr in candidates:
                print(
                    f"- [{listing.source}] {listing.title} | "
                    f"area={fr.detected_area} | price={fr.detected_price_inr} | {listing.url}"
                )
            if store:
                store.close()
            return 0
        logger.error("LLM_API_KEY is not configured. Aborting run.")
        if store:
            store.close()
        return 1

    evaluator = LLMEvaluator(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        target_budget_inr=settings.target_budget_inr,
        max_negotiable_inr=settings.max_negotiable_inr,
    )

    matches: list[MatchedListing] = []
    rejected_llm: list[tuple[Listing, int, str]] = []

    for idx, (listing, fr) in enumerate(candidates):
        if idx > 0:
            time.sleep(1.5)
        ev = evaluator.evaluate(listing, fr)
        if ev is None:
            # Don't record as seen on transient LLM failure so next run retries it
            continue

        if ev.include and ev.score >= settings.min_match_score:
            match = MatchedListing(listing=listing, filter_result=fr, evaluation=ev)
            match.rank_score = compute_rank_score(match)
            matches.append(match)
        else:
            rejected_llm.append((listing, ev.score, ev.reasoning))
            logger.debug("LLM rejected %s (score=%d): %s", listing.id, ev.score, ev.reasoning)

    # Sort best deals first (core area + preferred brand + <=₹3k tie-break boosted via rank_score)
    matches.sort(key=lambda m: (m.rank_score, m.evaluation.score), reverse=True)
    digest_matches = matches[: settings.max_digest_items]

    logger.info(
        "LLM evaluation complete: %d matched (sending top %d) | %d rejected",
        len(matches),
        len(digest_matches),
        len(rejected_llm),
    )

    if dry_run:
        messages = format_digest_messages(digest_matches)
        if not messages:
            print("[DRY RUN] Zero matches — Telegram would stay completely silent.")
        else:
            print("[DRY RUN] Telegram digest preview:\n")
            for idx, msg in enumerate(messages, start=1):
                print(f"--- Message {idx} ---")
                print(msg)
        if store:
            store.close()
        return 0

    notifier = TelegramNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
    )
    sent_ok = notifier.send_digest(digest_matches)

    if store:
        for listing, score, reasoning in rejected_llm:
            store.record(listing, decision="rejected_llm", reason=reasoning, score=score)
        if sent_ok:
            for match in digest_matches:
                store.record(
                    match.listing,
                    decision="matched",
                    reason=match.evaluation.reasoning,
                    score=match.evaluation.score,
                    notified=True,
                )
        store.close()

    return 0 if sent_ok else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Navi Mumbai Budget Office Chair Finder Agent"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run scan and evaluation without sending Telegram notifications.",
    )
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="Do not read or write the SQLite deduplication database.",
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    settings = load_settings()
    configure_logging(settings.log_level)

    dry_run = args.dry_run or settings.dry_run
    persist = not args.no_persist
    exit_code = run_pipeline(settings, dry_run=dry_run, persist=persist)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
