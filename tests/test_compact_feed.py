from datetime import datetime
import unittest
from xml.etree import ElementTree as ET

from one_ring_ads.compact_feed import OFFER_IDS, PRODUCT_COPY, canonical_card, render


RING_IDS = frozenset(OFFER_IDS[:7])


class CompactFeedTests(unittest.TestCase):
    def setUp(self):
        self.promo = (
            "<script>const campaignConfigured = true;"
            "const end = Date.parse('2026-12-15T00:00:00+03:00');"
            "const ring = { retail: 1000, sale: 850 };"
            "const byProduct = new Map(["
            + ",".join(f"['{product_id}', ring]" for product_id in OFFER_IDS if product_id in RING_IDS)
            + "]);</script>"
        )
        root = ET.Element("yml_catalog")
        shop = ET.SubElement(root, "shop")
        ET.SubElement(ET.SubElement(shop, "categories"), "category", id="1").text = "Кольца"
        offers = ET.SubElement(shop, "offers")
        for product_id in OFFER_IDS:
            for edition in ("1", "2"):
                offer = ET.SubElement(offers, "offer", id=product_id + edition, group_id=product_id)
                for k, v in {
                    "url": f"https://one-ring.life/catalog/tproduct/{product_id}-ring?editionuid={edition}",
                    "price": "1000", "currencyId": "RUR", "categoryId": "1",
                    "picture": "https://static.tildacdn.com/image.png",
                }.items():
                    ET.SubElement(offer, k).text = v
        self.source = ET.tostring(root)

    def get(self, url, price=1000):
        if url.endswith(".png"):
            return url, "image/png", b"image fixture"
        return url, "text/html", (
            f'<meta property="og:title" content="Кольцо">'
            f'<div class="js-product-price" data-product-price-def="{price}"></div>'
            + self.promo
        ).encode()

    def test_published_prices_and_exact_expiry(self):
        before = datetime.fromisoformat("2026-12-14T23:59:59+03:00")
        end = datetime.fromisoformat("2026-12-15T00:00:00+03:00")
        for instant, expected, old in ((before, "850.00", "1000.00"), (end, "1000.00", None)):
            root, _ = render(self.source, self.promo, self.get, instant)
            offers = root.findall("./shop/offers/offer")
            self.assertEqual([o.get("id") for o in offers], list(OFFER_IDS))
            for offer in offers:
                ring = offer.get("id") in RING_IDS
                self.assertEqual(offer.findtext("price"), expected if ring else "1000.00")
                self.assertEqual(offer.findtext("oldprice"), old if ring else None)
                self.assertNotIn("?", offer.findtext("url"))

    def test_card_price_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "расходится с YML"):
            render(self.source, self.promo, lambda url: self.get(url, 990),
                   datetime.fromisoformat("2026-12-10T00:00:00+03:00"))

    def test_tracking_in_source_needs_explicit_review(self):
        product_id = OFFER_IDS[0]
        base = f"https://one-ring.life/catalog/tproduct/{product_id}-ring"
        self.assertEqual(canonical_card(base + "?editionuid=10", product_id), base)
        with self.assertRaises(ValueError):
            canonical_card(base + "?editionuid=10&utm_source=old", product_id)

    def test_later_published_promotion_is_used_without_code_changes(self):
        self.promo = self.promo.replace("2026-12-15", "2027-01-10").replace("sale: 850", "sale: 810")
        now = datetime.fromisoformat("2027-01-09T23:00:00+03:00")
        root, _ = render(self.source, self.promo, self.get, now)
        self.assertEqual(root.findtext("./shop/offers/offer/price"), "810.00")

    def test_new_regular_price_without_promotion(self):
        self.promo = ""
        source = self.source.replace(b"<price>1000</price>", b"<price>1100</price>")
        now = datetime.fromisoformat("2027-01-09T23:00:00+03:00")
        root, _ = render(source, "", lambda url: self.get(url, 1100), now)
        self.assertEqual(root.findtext("./shop/offers/offer/price"), "1100.00")

    def test_incomplete_source_and_unrecognised_promotion_are_rejected(self):
        now = datetime.fromisoformat("2027-01-09T23:00:00+03:00")
        root = ET.fromstring(self.source)
        offers = root.find("./shop/offers")
        offers.remove(offers[0])
        offers.remove(offers[0])
        with self.assertRaisesRegex(ValueError, "Нет доступных вариантов"):
            render(ET.tostring(root), "", self.get, now)
        with self.assertRaisesRegex(ValueError, "конфигурация акции"):
            render(self.source, "<script>const campaignConfigured = true;</script>", self.get, now)

    def test_copy_preserves_offer_commerce_fields(self):
        instant = datetime.fromisoformat("2026-12-14T23:59:59+03:00")
        root, _ = render(self.source, self.promo, self.get, instant)
        offers = root.findall("./shop/offers/offer")
        self.assertEqual(set(PRODUCT_COPY), set(OFFER_IDS))
        self.assertEqual(len(offers), 11)
        self.assertIsNone(root.find("./shop/collections"))
        for offer in offers:
            product_id = offer.get("id")
            title, description = PRODUCT_COPY[product_id]
            self.assertEqual(offer.findtext("name"), title)
            self.assertEqual(offer.findtext("description"), description)
            self.assertEqual(offer.findtext("url"), f"https://one-ring.life/catalog/tproduct/{product_id}-ring")
            self.assertEqual(offer.findtext("picture"), "https://static.tildacdn.com/image.png")
            self.assertEqual(offer.findtext("currencyId"), "RUR")
            self.assertEqual(offer.findtext("categoryId"), "1")
            self.assertEqual(offer.findtext("price"), "850.00" if product_id in RING_IDS else "1000.00")
            self.assertEqual(offer.findtext("oldprice"), "1000.00" if product_id in RING_IDS else None)
