"""Read the original repository's product export and paired policy documents."""

import json
import re
from functools import lru_cache

from .catalog import parse_csv, validate_articles, validate_items
from .config import ROOT
from .retrieval import terms


@lru_cache(maxsize=1)
def vocabulary():
    return json.loads((ROOT / "data/catalog-terms.json").read_text(encoding="utf8"))


def aliases(field, label):
    return vocabulary()[field].get(label, "")


def products(reader):
    """Keep the original product ID even when several items have the same name."""
    metadata = {}

    def convert():
        required = {
            "category",
            "subcategory",
            "brand",
            "product_id",
            "product_name",
            "product_description",
            "price",
            "stock_quantity",
        }
        for index, row in enumerate(reader, 2):
            if (
                not required <= row.keys()
                or None in row
                or any(value is None for value in row.values())
            ):
                raise ValueError(f"Incomplete repository product at row {index}")
            category, kind, brand = (
                row[key].strip() for key in ("category", "subcategory", "brand")
            )
            sku = row["product_id"].strip().upper()
            if (
                not all((category, kind, brand))
                or max(map(len, (category, kind, brand))) > 120
            ):
                raise ValueError("Missing or invalid category or brand")
            tags = " ".join(
                (
                    category,
                    aliases("categories", category),
                    kind,
                    aliases("types", kind),
                    brand,
                    aliases("brands", brand),
                )
            )
            for phrase, synonyms in vocabulary()["features"].items():
                if phrase in row["product_name"].casefold():
                    tags += " " + synonyms
            info = {"category": category, "subcategory": kind, "brand": brand}
            ar = f"{brand} · {category} / {kind}"
            en = row["product_description"].strip()
            # Templates in the source occasionally have unfilled placeholders.
            en = "\n".join(
                line for line in en.splitlines() if not re.search(r"\{\w+\}", line)
            )
            if row.get("rating_avg"):
                if not row.get("review_count"):
                    raise ValueError(f"Missing review count at row {index}")
                score, count = float(row["rating_avg"]), int(row["review_count"])
                if not 0 < score <= 5 or count < 1:
                    raise ValueError("Invalid aggregate rating")
                info.update(rating=score, reviews=count)
                ar += f" · التقييم {score:g}/5 من {count} تقييم"
                en = f"Rated {score:g}/5 ({count} reviews).\n" + en
            metadata[sku] = info
            yield {
                "sku": sku,
                "en": row["product_name"],
                "stock": row["stock_quantity"],
                "price": row["price"],
                "tags": tags,
                "description_ar": ar,
                "description_en": en,
                "art": "headphones" if kind == "Headphones" else "",
            }

    items = validate_items(convert())
    for sku, item in items.items():
        item["details"].update(metadata[sku])
    return items


@lru_cache(maxsize=1000)
def filter_terms(field, value):
    from .needs import USE_WORDS

    return terms(value), terms(aliases(field, value)) - USE_WORDS


def narrow(items, query):
    """Intersect product type and brand before applying a price ceiling."""
    if not items or not items[0].get("subcategory"):
        return items
    filters = []
    for key, field in (
        ("category", "categories"),
        ("subcategory", "types"),
        ("brand", "brands"),
    ):
        options = {p[key] for p in items}
        matches = set()
        for v in options:
            if field == "types" and v in vocabulary()["categories"]:
                continue
            name, synonyms = filter_terms(field, v)
            if (name and name <= query) or query & synonyms:
                matches.add(v)
        if matches and len(matches) < len(options):
            filters.append((key, matches))
    features = query & terms("كوتشي سنيكرز صنادل صندل بوت لاسلكي لاسلكية وايرلس")
    if not filters and not features:
        return items
    from .needs import tags

    return [
        p
        for p in items
        if all(p[k] in values for k, values in filters)
        and (not features or features & tags(p))
    ]


# Only match the requested topic. Common heading words like "order" and
# "product" alone should not cause a catalogue search to print several policies.
SECTIONS = {
    "faq": {
        "Payment Methods": "الدفع دفع ادفع كاش فيزا تقسيط بطاقة بطاقات payment pay card cash visa",
        "Order Confirmation and Changes": "تعديل اعدل اغير confirmation changes amend",
        "Order Cancellations": "إلغاء الغي الغيه كنسل cancel cancellation",
        "Tracking Your Order": "تتبع tracking track",
        "Multiple Items in One Order": "شحنات منفصلة multiple split",
        "Out-of-Stock Items": "نفد خلصت خلص restock",
        "Contacting Support": "اتواصل التواصل contact",
        "Account and Order History": "حسابي حساب سجل history account",
        "International Customers": "جمارك customs duties",
    },
    "return_policy": {
        "Standard Return Window": "استرجاع ارجاع ارجع رجوع return returns",
        "How to Start a Return": "ازاي اجراءات خطوات start initiate",
        "Refund Process": "استرداد فلوسي refund refunds",
        "Category-Specific Return Rules": "فئة فئات category categories",
        "Damaged or Incorrect Items": "تالف مكسور غلط damaged incorrect",
        "Exchanges": "الاستبدال استبدال تبديل ابدل exchange exchanges",
        "Non-Returnable Items": "استثناءات مستثناة exceptions exclusions",
    },
    "shipping_policy": {
        "Delivery Times by Region": "شحن توصيل بتشحنوا بتوصلوا هيوصل يوصل مدة امتى delivery shipping ship deliver",
        "Processing Time": "تجهيز processing",
        "Shipping Costs": "تكلفة رسوم مصاريف مجاني cost costs fee fees free",
        "Category-Specific Shipping Notes": "فئات category categories",
        "Order Tracking": "تتبع track tracking",
        "Failed or Delayed Deliveries": "تأخير اتأخر تأخر delayed late",
        "International Shipping": "دولي دوليا international abroad",
    },
    "warranty_policy": {
        "Warranty Length by Category": "ضمان مدة سنة شهر warranty guarantee length",
        "General Warranty Terms": "تغطية بيغطي يغطي شروط terms covers coverage",
        "Making a Warranty Claim": "طلب مطالبة claim",
        "What Voids a Warranty": "يبطل يلغي void voids",
        "Extended Warranty Options": "ممتد تمديد extended extend",
    },
}
TRIGGERS = {
    "return_policy": "استرجاع ارجاع ارجع رجوع استرداد فلوسي استبدال تبديل ابدل تالف return returns refund refunds exchange exchanges damaged",
    "shipping_policy": "شحن توصيل بتشحنوا بتوصلوا هيوصل يوصل تجهيز delivery shipping ship deliver",
    "warranty_policy": "ضمان warranty guarantee",
}


def sections(path):
    text = path.read_text(encoding="utf-8-sig").strip()
    return [part.split("\n", 1) for part in re.split(r"\n\s*\n", text)[2:]]


def policies(folder):
    docs, groups = [], []
    for group, keywords in SECTIONS.items():
        ar = sections(folder / f"{group}_ar.txt")
        en = sections(folder / f"{group}_en.txt")
        if len(ar) != len(en) or {part[0] for part in en} != keywords.keys():
            raise ValueError(
                f"Review repository policy headings and translations for {group}"
            )
        for (title_ar, ar_text), (title_en, en_text) in zip(ar, en, strict=True):
            docs.append(
                {
                    "title": f"{title_ar} / {title_en}",
                    "tags": keywords[title_en],
                    "ar": ar_text,
                    "en": en_text,
                }
            )
            groups.append(group)
    checked = validate_articles(docs)
    return [dict(doc, group=g) for doc, g in zip(checked, groups, strict=True)]


def related_sections(docs, query):
    hits = []
    for group, keywords in SECTIONS.items():
        if group in TRIGGERS and not query & terms(TRIGGERS[group]):
            continue
        weights = []
        for doc in docs:
            if doc.get("group") != group:
                continue
            label = doc["title"].split(" / ", 1)[-1]
            overlap = query & terms(doc["tags"])
            if group == "faq" and not overlap:
                continue
            specific = overlap - terms(TRIGGERS.get(group, ""))
            weight = (len(specific), len(overlap), label == next(iter(keywords)))
            weights.append((weight, doc))
        if weights:
            hits.append(max(weights, key=lambda x: x[0])[1])
    return hits


def snapshot(folder):
    items = parse_csv((folder / "raw/products.csv").read_text(encoding="utf-8-sig"))
    return items, policies(folder / "policies")
