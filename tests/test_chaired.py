from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.evaluator import _extract_json_object
from src.filters import extract_prices_inr, run_deterministic_filter
from src.models import EvaluationResult, Listing, MatchedListing
from src.notifier import format_digest_messages
from src.sources.web_search import _infer_id_and_source
from src.storage import SeenStore, normalize_url


def make_listing(**overrides) -> Listing:
    base = {
        "id": "reddit:test1",
        "source": "reddit:r/MumbaiMarketplace",
        "title": "Selling Featherlite ergonomic mesh chair with headrest in Seawoods",
        "description": "Used 1 year, great lumbar support, asking Rs. 2,800. Pickup only.",
        "url": "https://www.reddit.com/r/MumbaiMarketplace/comments/test1/chair/",
    }
    base.update(overrides)
    return Listing(**base)


class FilterTests(unittest.TestCase):
    def test_accepts_core_navi_mumbai_chair(self) -> None:
        fr = run_deterministic_filter(make_listing())
        self.assertTrue(fr.passed)
        self.assertEqual(fr.detected_area, "Seawoods")
        self.assertTrue(fr.is_core_area)
        self.assertEqual(fr.detected_price_inr, 2800)
        self.assertFalse(fr.price_negotiable_band)
        self.assertEqual(fr.preferred_brand, "Featherlite")

    def test_kharghar_not_rejected_by_khar_mumbai(self) -> None:
        lst = make_listing(
            id="reddit:kharghar1",
            title="Office mesh chair in Kharghar Sector 12 - ₹3,000",
            description="High back ergonomic chair with headrest.",
        )
        fr = run_deterministic_filter(lst)
        self.assertTrue(fr.passed)
        self.assertEqual(fr.detected_area, "Kharghar")
        self.assertTrue(fr.is_core_area)

    def test_rejects_mumbai_suburbs_and_thane(self) -> None:
        for area in ["Andheri", "Powai", "Bandra", "Vile Parle", "Khar", "Thane"]:
            with self.subTest(area=area):
                lst = make_listing(
                    id=f"reddit:rej_{area}",
                    title=f"Featherlite ergonomic chair for sale in {area} - ₹2,500",
                    description="High back with headrest.",
                )
                fr = run_deterministic_filter(lst)
                self.assertFalse(fr.passed)
                self.assertTrue(fr.reason.startswith("rejected_area:"))

    def test_navimumbai_sub_allows_unspecified_area(self) -> None:
        lst = make_listing(
            id="reddit:nm_unspec",
            source="reddit:r/navimumbai",
            title="Selling my Wakefit office chair - 3.5k negotiable",
            description="Moving out soon, great condition.",
        )
        fr = run_deterministic_filter(lst)
        self.assertTrue(fr.passed)
        self.assertEqual(fr.detected_area, "Navi Mumbai (unspecified)")
        self.assertFalse(fr.is_core_area)
        self.assertTrue(fr.price_negotiable_band)
        self.assertEqual(fr.detected_price_inr, 3500)

    def test_mumbaimarketplace_rejects_unspecified_area(self) -> None:
        lst = make_listing(
            id="reddit:mm_unspec",
            source="reddit:r/MumbaiMarketplace",
            title="Selling ergonomic chair - ₹2,500",
            description="Great condition, DM for location.",
        )
        fr = run_deterministic_filter(lst)
        self.assertFalse(fr.passed)
        self.assertEqual(fr.reason, "no_navi_mumbai_area")

    def test_rejects_wtb_and_sold_and_non_office(self) -> None:
        cases = [
            ("WTB ergonomic chair in Vashi", "Looking for a budget chair", "wtb_or_question"),
            ("[SOLD] Office chair in Nerul ₹2500", "Already picked up", "already_sold"),
            ("Selling 4 dining chairs in Belapur", "Wooden dining chairs", "non_office_chair"),
        ]
        for title, desc, expected in cases:
            with self.subTest(title=title):
                fr = run_deterministic_filter(make_listing(title=title, description=desc))
                self.assertFalse(fr.passed)
                self.assertEqual(fr.reason, expected)

    def test_over_budget_single_rejected_but_bundle_kept(self) -> None:
        single = make_listing(
            id="reddit:exp",
            title="Green Soul ergonomic chair in Vashi",
            description="Selling for ₹7,500 fixed.",
        )
        self.assertFalse(run_deterministic_filter(single).passed)

        bundle = make_listing(
            id="reddit:bundle",
            title="Move-out sale in Vashi: desk, chair, shelf",
            description="Total ₹9,000 for everything, chair alone negotiable.",
        )
        fr = run_deterministic_filter(bundle)
        self.assertTrue(fr.passed)
        self.assertTrue(fr.is_bundle_post)

    def test_price_extraction_variants(self) -> None:
        self.assertEqual(extract_prices_inr("₹3,000"), [3000])
        self.assertEqual(extract_prices_inr("Rs. 2500"), [2500])
        self.assertEqual(extract_prices_inr("3.5k negotiable"), [3500])
        self.assertEqual(extract_prices_inr("2800/-"), [2800])


class StorageTests(unittest.TestCase):
    def test_dedup_by_id_url_and_fingerprint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "test.db")
            store = SeenStore(db_path)
            lst = make_listing(
                url="https://www.reddit.com/r/MumbaiMarketplace/comments/test1/chair/?utm_source=share"
            )
            self.assertFalse(store.has_seen(lst))
            store.record(lst, decision="matched", score=88, notified=True)
            self.assertTrue(store.has_seen(lst))

            # Same URL without UTM query param
            same_url = make_listing(
                id="reddit:different_id",
                title="Completely renamed title",
                url="https://www.reddit.com/r/MumbaiMarketplace/comments/test1/chair",
            )
            self.assertTrue(store.has_seen(same_url))

            # Same source + title fingerprint (repost)
            repost = make_listing(
                id="reddit:repost1",
                url="https://www.reddit.com/r/MumbaiMarketplace/comments/repost1/chair",
            )
            self.assertTrue(store.has_seen(repost))
            self.assertEqual(
                normalize_url(lst.url),
                "https://www.reddit.com/r/MumbaiMarketplace/comments/test1/chair",
            )
            store.close()


class NotifierAndEvaluatorTests(unittest.TestCase):
    def test_empty_matches_returns_no_messages(self) -> None:
        self.assertEqual(format_digest_messages([]), [])

    def test_html_escape_and_negotiation_tip(self) -> None:
        lst = make_listing(title="Featherlite <Liberate> & Mesh Chair")
        fr = run_deterministic_filter(lst)
        ev = EvaluationResult(
            include=True,
            score=87,
            area="Seawoods",
            price_display="₹3,800 (negotiable)",
            headrest_status="confirmed",
            fit_6ft1="good",
            brand="Featherlite",
            reasoning="Strong high-back & mesh option <ideal> for 6'1\".",
            negotiation_tip="Offer ₹2,900 with same-day pickup.",
        )
        msgs = format_digest_messages([MatchedListing(listing=lst, filter_result=fr, evaluation=ev, rank_score=95)])
        self.assertEqual(len(msgs), 1)
        self.assertIn("&lt;Liberate&gt; &amp; Mesh Chair", msgs[0])
        self.assertIn("Offer ₹2,900 with same-day pickup.", msgs[0])
        self.assertIn("⭐", msgs[0])  # Core area badge

    def test_extract_json_with_fences(self) -> None:
        raw = 'Here is the result:\n```json\n{"include": true, "score": 80}\n```'
        self.assertEqual(_extract_json_object(raw), {"include": True, "score": 80})

    def test_web_search_id_and_source_inference(self) -> None:
        self.assertEqual(
            _infer_id_and_source("https://www.reddit.com/r/navimumbai/comments/abc123/selling_chair/"),
            ("reddit:abc123", "reddit:r/navimumbai"),
        )
        self.assertEqual(
            _infer_id_and_source("https://www.reddit.com/r/MumbaiMarketplace/comments/xyz789/chair/"),
            ("reddit:xyz789", "reddit:r/MumbaiMarketplace"),
        )
        self.assertEqual(
            _infer_id_and_source("https://www.olx.in/item/office-chair-iid-1799999999"),
            ("olx:1799999999", "olx"),
        )


if __name__ == "__main__":
    unittest.main()
