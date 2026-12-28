"""Build a compact local YML feed from One Ring's public Tilda catalog."""
import argparse
from copy import deepcopy
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from html.parser import HTMLParser
from http.client import IncompleteRead
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from urllib.request import urlopen
from xml.etree import ElementTree as ET

SITE = "https://one-ring.life/"
CATALOG = SITE + "catalog"
SOURCE = SITE + "tstore/yml/b12738105ae84fc9cfc0874e58e816df.yml"
OFFER_IDS = (
    "736771651103", "574807180333", "632267098303", "186171009673",
    "658441216003", "813150381703", "233508283203",
    "554478522523", "188517353573", "310885726853", "472312617973",
)


# Approved copy is editorial only. The public catalog still supplies commerce data.
PRODUCT_COPY = {
    "736771651103": (
        "Умное кольцо One Ring — холодное серебро",
        "Отслеживание сна, пульса и активности. Виброуведомления и тихий будильник.",
    ),
    "574807180333": (
        "Умное кольцо One Ring — тёмное серебро",
        "Показатели сна, пульса и активности в приложении. Уведомления вибрацией.",
    ),
    "632267098303": (
        "Умное кольцо One Ring — цвет «Чистое золото»",
        "Отслеживание сна и пульса. Тихий будильник с вибрацией.",
    ),
    "186171009673": (
        "Умное кольцо One Ring — цвет «Розовое золото»",
        "Отслеживание сна, пульса и активности. Настраиваемые виброуведомления.",
    ),
    "658441216003": (
        "Умное кольцо One Ring Display — серебристое",
        "Время, пульс и заряд на дисплее кольца. Три уровня вибрации.",
    ),
    "813150381703": (
        "Умное кольцо One Ring Display — чёрное",
        "Дисплей на кольце, управление жестами и три уровня вибрации.",
    ),
    "233508283203": (
        "Умное кольцо One Ring Display — золотистое",
        "Время, пульс и заряд на дисплее кольца. Управление жестами.",
    ),
    "554478522523": (
        "Свадебный комплект One Ring — два умных кольца",
        "Два кольца One Ring. Для каждого можно выбрать свой цвет и размер.",
    ),
    "188517353573": (
        "Умное кольцо One Ring и наручный виброметроном",
        "Кольцо One Ring и наручный метроном Feel the Rhythm с вибрацией.",
    ),
    "310885726853": (
        "Комплект One Ring и Keep Mindful Ring",
        "В комплекте два кольца: One Ring и Keep Mindful Ring.",
    ),
    "472312617973": (
        "«Сердца трёх» — комплект из трёх колец One Ring",
        "Три кольца One Ring. Цвет и размер каждого можно выбрать отдельно.",
    ),
}


def fetch(url):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=15) as response:
                return response.geturl(), response.headers.get_content_type(), response.read()
        except HTTPError as error:
            if error.code not in (403, 429, 502, 503, 504) or attempt == 2:
                raise
        except (IncompleteRead, TimeoutError):
            if attempt == 2:
                raise ValueError(f"Tilda returned an incomplete response: {url}") from None


def amount(value):
    if not value or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError(f"Некорректная цена: {value!r}")
    price = Decimal(value)
    if price <= 0 or price != price.quantize(Decimal("0.01")):
        raise ValueError(f"Некорректная цена: {value!r}")
    return price


def canonical_card(url, product_id):
    location = urlsplit(url)
    if (location.scheme != "https" or location.netloc != "one-ring.life"
            or not location.path.startswith(f"/catalog/tproduct/{product_id}-")
            or location.fragment or any(key != "editionuid" for key, _ in parse_qsl(location.query))):
        raise ValueError(f"Неожиданный URL карточки {product_id}")
    return urlunsplit(location._replace(query=""))


class CardHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.prices = set()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "meta" and fields.get("property") == "og:title":
            self.title = fields.get("content", "").strip()
        if "js-product-price" in fields.get("class", "").split() and fields.get("data-product-price-def"):
            self.prices.add(amount(fields["data-product-price-def"]))


def published_promotion(page):
    # Parse only the known published configuration; never execute remote JavaScript.
    matches = re.findall(r"<script\b[^>]*>(.*?)</script>", page, re.S | re.I)
    scripts = [part for part in matches if "campaignConfigured" in part and "const byProduct" in part]
    if not scripts and not any(marker in page for marker in ("campaignConfigured", "or-sale-price")):
        return None
    if len(scripts) != 1:
        raise ValueError("Не найдена однозначная конфигурация акции на сайте")
    script = scripts[0]
    flag = re.search(r"const campaignConfigured = (true|false);", script)
    end = re.search(r"const end = Date\.parse\('([^']+)'\);", script)
    mapping = re.search(r"const byProduct = new Map\(\[(.*?)\]\);", script, re.S)
    if not (flag and end and mapping):
        raise ValueError("Изменился формат опубликованных условий акции")
    expires = datetime.fromisoformat(end[1])
    if expires.utcoffset() is None:
        raise ValueError("Сайт не указал часовой пояс акции")
    rules = {}
    for name, retail, sale in re.findall(r"const (\w+) = \{ retail: (\d+), sale: (\d+) \};", script):
        regular, discounted = amount(retail), amount(sale)
        if discounted >= regular:
            raise ValueError(f"Акционная цена {name} должна быть ниже обычной")
        rules[name] = (regular, discounted)
    ids = re.findall(r"\['(\d+)',\s*(\w+)\]", mapping[1])
    if not ids or len(ids) != len({product_id for product_id, _ in ids}):
        raise ValueError("Неоднозначный ассортимент акции")
    return flag[1] == "true", expires, {product_id: rules[rule] for product_id, rule in ids}


def single(values, field, product_id):
    values = set(values)
    if len(values) != 1 or not next(iter(values)):
        raise ValueError(f"У вариантов карточки {product_id} расходится поле {field}")
    return next(iter(values))


def candidates(xml):
    root = ET.fromstring(xml)
    shop = root.find("shop")
    if root.tag != "yml_catalog" or shop is None:
        raise ValueError("Источник Tilda не вернул YML")
    grouped = defaultdict(list)
    for offer in shop.findall("./offers/offer"):
        if offer.get("group_id") in OFFER_IDS:
            grouped[offer.get("group_id")].append(offer)
    rows = []
    for product_id in OFFER_IDS:
        variants = grouped[product_id]
        if not variants or all(v.get("available") == "false" for v in variants):
            raise ValueError(f"Нет доступных вариантов карточки {product_id}")
        def field(name):
            return single((v.findtext(name) for v in variants), name, product_id)
        if field("currencyId") not in {"RUB", "RUR"}:
            raise ValueError(f"Неожиданная валюта карточки {product_id}")
        picture = field("picture")
        if urlsplit(picture).scheme != "https" or not urlsplit(picture).hostname:
            raise ValueError(f"Некорректный URL изображения {product_id}")
        rows.append((product_id,
                     single((canonical_card(v.findtext("url") or "", product_id) for v in variants), "url", product_id),
                     picture, amount(field("price")), field("categoryId")))
    categories = {node.get("id"): node.text for node in shop.findall("./categories/category")}
    return rows, categories


def render(xml, catalog_html, get, now):
    rows, categories = candidates(xml)
    promotion = published_promotion(catalog_html)

    def verified(row):
        product_id, card, picture, retail, category = row
        final, content, body = get(card)
        if (content != "text/html" or canonical_card(final, product_id) != card):
            raise ValueError(f"Карточка не подтверждена: {card}")
        markup = body.decode("utf-8")
        page = CardHTML()
        page.feed(markup)
        if not page.title or page.prices != {retail}:
            raise ValueError(f"Цена карточки {product_id} расходится с YML Tilda")
        price = next(iter(page.prices))
        oldprice = None
        if published_promotion(markup) != promotion:
            raise ValueError(f"Условия акции на карточке {product_id} расходятся с каталогом")
        if promotion and product_id in promotion[2]:
            enabled, expires, rules = promotion
            if rules[product_id][0] != price:
                raise ValueError(f"Условия акции на карточке {product_id} расходятся с каталогом и YML")
            if enabled and now < expires:
                oldprice, price = rules[product_id]
        image_url, content, image_body = get(picture)
        if (urlsplit(image_url).scheme != "https" or not content.startswith("image/") or not image_body):
            raise ValueError(f"Недоступно изображение карточки {product_id}")
        return product_id, page.title, card, picture, price, oldprice, category

    with ThreadPoolExecutor(max_workers=3) as pool:
        offers = list(pool.map(verified, rows))

    root = ET.Element("yml_catalog", date=now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M"))
    shop = ET.SubElement(root, "shop")
    for key, value in (("name", "One Ring"), ("company", "One Ring"), ("url", SITE)):
        ET.SubElement(shop, key).text = value
    ET.SubElement(ET.SubElement(shop, "currencies"), "currency", id="RUR", rate="1")
    tree_categories = ET.SubElement(shop, "categories")
    for category in sorted({row[-1] for row in offers}):
        if not categories.get(category):
            raise ValueError(f"В выгрузке Tilda отсутствует категория {category}")
        ET.SubElement(tree_categories, "category", id=category).text = categories[category]
    collection = ET.SubElement(shop, "offers")
    for product_id, _, card, picture, price, oldprice, category in offers:
        offer = ET.SubElement(collection, "offer", id=product_id)
        name, description = PRODUCT_COPY[product_id]
        fields = {"name": name, "description": description, "url": card, "price": f"{price:.2f}",
                  "currencyId": "RUR",
                  "categoryId": category, "picture": picture}
        if oldprice is not None:
            fields["oldprice"] = f"{oldprice:.2f}"
        for field, value in fields.items():
            ET.SubElement(offer, field).text = value
    ET.indent(root)
    return root, offers


def expand_product_sizes(root, source_xml, get):
    """Replace one generic offer with the distinct sizes exported by Tilda."""
    product_id = "736771651103"
    collection = root.find("./shop/offers")
    parent = collection.find(f"offer[@id='{product_id}']")
    used_ids = {offer.get("id") for offer in collection}
    seen_sizes = set()
    versions = []
    for source in ET.fromstring(source_xml).findall("./shop/offers/offer"):
        if source.get("group_id") != product_id or source.get("available") == "false":
            continue
        identifier = source.get("id", "")
        url = source.findtext("url", "")
        size = source.findtext("param[@name='Размер (6-13)']", "").strip()
        if (not re.fullmatch(r"[0-9]+", identifier) or identifier in used_ids
                or size not in {str(i) for i in range(6, 14)} or size in seen_sizes
                or parse_qsl(urlsplit(url).query) != [("editionuid", identifier)]
                or canonical_card(url, product_id) != parent.findtext("url")):
            raise ValueError(f"Некорректный или повторный вариант {identifier}")
        final, content, body = get(url)
        page = CardHTML()
        page.feed(body.decode("utf-8"))
        if (content != "text/html" or urlsplit(final) != urlsplit(url)
                or not page.title or page.prices != {amount(source.findtext("price"))}):
            raise ValueError(f"Карточка варианта {identifier} не подтверждена")
        offer = deepcopy(parent)
        offer.set("id", identifier)
        offer.set("group_id", product_id)
        offer.find("name").text += f", размер {size}"
        offer.find("url").text = url
        ET.SubElement(offer, "param", name="Размер").text = size
        versions.append(offer)
        used_ids.add(identifier)
        seen_sizes.add(size)
    if not versions:
        raise ValueError("В Tilda нет размеров для карточки One Ring")
    index = list(collection).index(parent)
    collection.remove(parent)
    for offset, offer in enumerate(versions):
        collection.insert(index + offset, offer)
    ET.indent(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/one-ring-compact.yml"))
    parser.add_argument("--publication", action="store_true", help="Записать JSON для публикации вместо XML")
    args = parser.parse_args()
    if args.publication and args.output.suffix.lower() != ".json":
        parser.error("Для --publication укажите --output с расширением .json")
    try:
        _, _, xml = fetch(SOURCE)
        _, _, html = fetch(CATALOG)
        page = html.decode("utf-8")
        checked = datetime.now(timezone.utc)
        root, offers = render(xml, page, fetch, checked)
        expand_product_sizes(root, xml, fetch)
        finished = datetime.now(timezone.utc)
        promo = published_promotion(page)
        boundary = promo[1] if promo and promo[0] and checked < promo[1] else None
        if boundary and finished >= boundary:
            raise ValueError("Акция закончилась во время проверки. Запустите сбор заново")
        encoded = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        if args.publication:
            encoded = json.dumps({
                "xml": encoded.decode("utf-8"),
                "sha256": sha256(encoded).hexdigest(),
                "checkedAt": checked.isoformat(),
                "priceValidUntil": boundary.isoformat() if boundary else None,
            }, ensure_ascii=False).encode("utf-8")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=args.output.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(encoded)
            except Exception:
                stream.close()
                tmp.unlink()
                raise
        try:
            tmp.replace(args.output)
        finally:
            tmp.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, ET.ParseError) as error:
        parser.exit(1, f"Фид не обновлён: {error}\n")
    for product_id, _, _, _, price, _, _ in offers:
        print(f"{product_id}\t{PRODUCT_COPY[product_id][0]}\t{price:.2f} ₽")
    print(args.output)


if __name__ == "__main__":
    main()
