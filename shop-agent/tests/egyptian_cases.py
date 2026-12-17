"""Synthetic Egyptian Arabic shopping conversations, grouped by shopper task.

Each tuple is a fresh session. Check the cart at every step, even for questions.
All total amounts in the assertions are in piastres.
"""


def turn(text, **expect):
    return {"text": text, "expect": {"cart": {}, **expect}}


def pick(text, *skus, **expect):
    return turn(text, skus=list(skus), **expect)


def bag(text, total, **cart):
    return turn(text, kind="cart", cart=cart, total=total)


def policy(text, *parts):
    return turn(text, tools=["read_policy"], contains=list(parts))


def reject(text):
    return turn(text, kind="paused")


def sold(text):
    return pick(text, "BUD", unavailable="PRO", contains=["نفد"])


def person(text):
    return turn(text, kind="handoff", human=True)


def compare(text, *skus):
    return pick(text, *skus, kind="compare", tools=["compare_products"])


def clarify(text):
    return turn(text, kind="clarify", skus=None)


def price(text, sku="LITE"):
    return pick(text, sku, objection="price")


def discount(text):
    return turn(text, objection="discount", contains=["خصم معتمد"])


def other_shop(text):
    return turn(text, objection="competitor", ceiling=1500, contains=["المتجر التاني"])


def add_air(text="ضيفها"):
    return bag(text, 140000, AIR=1)


def add_lite(text="ماشي"):
    return bag(text, 104000, LITE=1)


def add_bud(text="تمام"):
    return bag(text, 90000, BUD=1)


AIR = pick("سماعة إير", "AIR")
LITE = pick("سماعة لايت", "LITE")
BUD = pick("بودز ميني", "BUD")
TRAVEL = pick("رشحلي سماعة للسفر في حدود ١٥٠٠", "AIR", ceiling=1500)
PAIR = compare("قارن بين سماعة إير وسماعة لايت", "AIR", "LITE")
CART = add_air("ضيف سماعة إير")
UNCHANGED = {"cart": {"AIR": 1}, "total": 140000}

CASES = {
    "spelling": [
        (pick("عاوز سماعه لايت بكام", "LITE"), add_lite()),
        (pick("سمعات للسفر", "AIR"), policy("الضمان كام؟", "سنة")),
        (pick("عايز سمّاعه للاجتماعات", "LITE"), add_lite("ضيفها")),
        (pick("محتاج سمااااعة للچيم", "BUD"), add_bud()),
        (pick("هيد فون للسفر", "AIR"), add_air()),
        (pick("سماعات للمكلمات", "LITE"), add_lite("خلاص هاخدها")),
        (pick("بودس مينى متاحه؟", "BUD"), add_bud("ضيف الأولى")),
        (pick("سماعه لايتت", "LITE"), policy("الاسترجاع؟", "١٤")),
        (pick("سماعات للمزاكرة بعزل", "AIR"), reject("هفكر")),
        (pick("سماعه للتمرينات", "BUD"), add_bud("حطها")),
        (pick("ساعه سمارت", "PULSE"), policy("فيه ضمان", "سنة")),
        (pick("عايز سبـيكر للمزيكا", "BEAT"), reject("مش دلوقتي")),
        (pick("هيدفونز للمكالمات", "LITE"), add_lite("أيوه")),
        (pick("رشحلى سمعات للجيم", "BUD"), policy("والشحن", "50")),
        (pick("عايز حاجه للمواصلات", "AIR"), add_air("تمام")),
        (pick("اير بودز ميني", "BUD"), add_bud("حطها في السلة")),
        (pick("عايز سماعة للميتنجات", "LITE"), policy("الدفع ازاي", "نقدًا")),
        (pick("محتاج سماعه و عزل دوشه", "AIR"), add_air("يلا")),
        (pick("عندكو سماعه للسففر", "AIR"), reject("لأ شكرا")),
        (pick("سماعات للجيم بحد اقصى ٩٠٠", "BUD", ceiling=900), add_bud()),
    ],
    "needs": [
        (clarify("عايز هدية"), pick("سماعة للشغل", "LITE")),
        (TRAVEL, pick("غيرت رأيي عايزها للجيم", "BUD"), add_bud()),
        (pick("سماعة للمكالمات", "LITE"), pick("لا للسفر", "AIR")),
        (pick("سماعات للتمرين", "BUD"), pick("خليها للمكالمات", "LITE")),
        (pick("سماعة للسفر", "AIR"), pick("طب للمحاضرات والمايك", "LITE")),
        (turn("سماعة للسفر والمكالمات", kind="clarify"), pick("للسفر", "AIR")),
        (
            turn("عايز سماعة للجيم وللمكالمات", kind="clarify"),
            pick("المكالمات أهم", "LITE"),
        ),
        (
            pick("سماعة بعزل للسفر", "AIR"),
            turn("غالية بس لازم عزل", kind="clarify"),
            pick("مش لازم العزل", "LITE"),
        ),
        (pick("رشحلي سماعات للشغل", "LITE"), pick("الأهم عزل الضوضاء", "AIR")),
        (AIR, pick("بدل السماعة عايز ساعة ذكية", "PULSE")),
        (BUD, pick("سيبك منها عايز سبيكر", "BEAT")),
        (LITE, clarify("ابدأ من جديد"), pick("عايز ساعة جري", "PULSE")),
        (TRAVEL, clarify("من الأول"), pick("مكبر بيت", "BEAT", ceiling=None)),
        (pick("عايز سماعات لازم فيها عزل", "AIR"), clarify("لازم كمان ضد المياه")),
        (
            clarify("محتاج سماعة لازم تكون ضد المياه"),
            pick("مش ضروري، سماعة للمكالمات", "LITE"),
        ),
        (TRAVEL, price("غالية"), pick("طب أرخص كمان", "BUD")),
        (AIR, pick("عايز بديل", "LITE"), compare("قارن بينهم", "AIR", "LITE")),
        (pick("سماعات للشغل في حدود ١١٠٠", "LITE"), clarify("السفر أهم")),
        (TRAVEL, pick("بلاش سفر، للجيم بس", "BUD")),
        (
            pick("محتاج عزل للمذاكرة", "AIR"),
            reject("هفكر شويه"),
            pick("طب بودز ميني", "BUD"),
        ),
    ],
    "budget": [
        (
            turn("ميزانيتي ألف ونص", kind="clarify", ceiling=1500),
            pick("سماعة للسفر", "AIR"),
        ),
        (turn("معايا ألف", ceiling=1000), pick("سماعة للمكالمات", "LITE")),
        (turn("آخري تسعمية", ceiling=900), pick("سماعات", "BUD")),
        (turn("لحد تمنمية وخمسين", ceiling=850), pick("بودز", "BUD")),
        (turn("في حدود ألف ومية", ceiling=1100), pick("هيدفون", "LITE")),
        (turn("حدودي ألف وربع", ceiling=1250), pick("سماعات للمكالمات", "LITE")),
        (turn("معايا الف وتلتمية", ceiling=1300), clarify("عايزها للسفر")),
        (turn("سقفي ألف وأربعمية جنيه", ceiling=1400), pick("سماعة سفر", "AIR")),
        (turn("ميزانيتي الفين ونص", ceiling=2500), pick("ساعة بالس", "PULSE")),
        (pick("سماعة للمكالمات في حدود ١٬١٠٠ ج", "LITE", ceiling=1100), add_lite()),
        (pick("عايز سماعة ب٩٠٠ جنيه", "BUD", ceiling=900), add_bud()),
        (pick("محتاج سماعات لحد ١٠٠٠ شامل الشحن", "BUD"), add_bud("ضيفها")),
        (pick("سماعة under 1000 بالشحن", "BUD"), reject("شكرا")),
        (
            pick("سماعات لحد ألف", "BUD", "LITE"),
            pick("قصدي شامل الشحن", "BUD", contains=["900"]),
        ),
        (TRAVEL, clarify("نزلت الميزانية لـ ٩٠٠ جنيه")),
        (
            pick("سماعات لحد ٩٠٠", "BUD"),
            pick("ممكن أوصل لـ ١٤٠٠ للسفر", "AIR", ceiling=1400),
        ),
        (clarify("معايا ٨٩٩ شامل التوصيل وعايز سماعات"), pick("طب ٩٠٠ بالشحن", "BUD")),
        (pick("سماعة للجيم ما تزيدش عن ٩٥٠", "BUD", ceiling=950), add_bud("أيوة")),
        (
            pick("سماعة إير بس ميزانيتي ١٣٥٠", "AIR", contains=["1,400", "ميزانيتك"]),
            turn("تمام"),
        ),
        (
            pick("عايز سماعة للمكالمات بين ۹۰۰ و ۱۲۰۰", "LITE", ceiling=1200),
            add_lite("حطها"),
        ),
    ],
    "negotiation": [
        (AIR, discount("آخرها كام؟")),
        (BUD, discount("تعمل كام في الآخر")),
        (LITE, discount("مفيش خصم ليا؟")),
        (AIR, discount("آخر كلام كام")),
        (TRAVEL, discount("تنزل شوية في السعر؟")),
        (LITE, discount("ممكن تظبطلي السعر")),
        (BUD, discount("طب لو خدت اتنين في تخفيض؟")),
        (AIR, discount("اعمل حسابي في السعر")),
        (TRAVEL, other_shop("لقيتها عند حد تاني ب٨٠٠")),
        (TRAVEL, other_shop("المنافس بيبيعها ب ١٠٠٠ جنيه")),
        (TRAVEL, other_shop("على أمازون ب٩٩٠ جنيه")),
        (TRAVEL, other_shop("شوفتها في محل تاني ب٨٥٠")),
        (TRAVEL, other_shop("برا أرخص بكتير ب ٧٥٠")),
        (TRAVEL, price("غالية عليا"), add_lite()),
        (LITE, price("فوق ميزانيتي", "BUD"), add_bud()),
        (AIR, price("في حاجة أوفر؟"), reject("هفكر")),
        (AIR, price("السعر عالي أوي"), policy("طيب والضمان؟", "سنة")),
        (TRAVEL, price("مش هقدر أدفع المبلغ ده"), add_lite("ضيفها")),
        (BUD, turn("محتاج حاجة أرخص", objection="price", kind="clarify")),
        (AIR, price("كتير عليا"), turn("مش متأكد", objection="hesitation")),
    ],
    "compare": [
        (PAIR, pick("الأولى", "AIR"), add_air("تمام")),
        (PAIR, pick("التانية", "LITE"), add_lite()),
        (PAIR, add_air("ضيف الأول")),
        (PAIR, add_lite("حط التاني")),
        (PAIR, add_lite("ضيف رقم ٢")),
        (PAIR, pick("رقم واحد بكام", "AIR", contains=["1,400"])),
        (PAIR, pick("أنهي أوفر", "LITE")),
        (PAIR, pick("مين فيهم أرخص؟", "LITE")),
        (PAIR, pick("أنهي واحدة للمكالمات", "LITE")),
        (PAIR, pick("مين فيهم للسفر", "AIR")),
        (PAIR, clarify("التالت")),
        (PAIR, clarify("ضيفها")),
        (
            compare("الفرق بين بودز ميني وسماعة إير", "BUD", "AIR"),
            add_bud("ضيف أول واحدة"),
        ),
        (compare("سماعة لايت ولا سماعة إير؟", "LITE", "AIR"), add_air("ضيف التانية")),
        (compare("قارن سماعة لايت ببودز ميني", "LITE", "BUD"), add_bud("حط التاني")),
        (
            compare("سماعة إير vs سماعة لايت", "AIR", "LITE"),
            turn("محتار", kind="compare"),
        ),
        (
            compare("قارن بين ساعة بالس ومكبر بيت", "PULSE", "BEAT"),
            bag("ضيف التاني", 170000, BEAT=1),
        ),
        (
            pick("سماعات تحت ألف", "BUD", "LITE"),
            compare("قارنهم", "BUD", "LITE"),
            add_lite("ضيف التاني"),
        ),
        (PAIR, LITE, compare("وضح الفرق تاني", "AIR", "LITE")),
        (PAIR, pick("التاني بكام بالشحن", "LITE", contains=["1,040"])),
    ],
    "compound": [
        (
            AIR,
            turn(
                "ضيفها وقولي الضمان والشحن",
                cart={"AIR": 1},
                tools=["set_cart", "read_policy"],
                contains=["سنة", "٥ أيام", "1,400"],
            ),
        ),
        (BUD, turn("حطها وعرفني الاسترجاع", cart={"BUD": 1}, contains=["١٤", "900"])),
        (
            LITE,
            turn(
                "ضيفها وقوللي الدفع والضمان", cart={"LITE": 1}, contains=["نقدًا", "سنة"]
            ),
        ),
        (
            policy("الضمان والاسترجاع", "سنة", "١٤"),
            policy("والدفع والتوصيل؟", "نقدًا", "50"),
        ),
        (
            policy("ينفع أرجعها وفي ضمان؟", "١٤", "سنة"),
            policy("طب ازاي ألغي", "التجهيز"),
        ),
        (
            policy("بتوصلوا امتى وادفع ازاي", "٥ أيام", "نقدًا"),
            policy("والاستبدال؟", "١٤"),
        ),
        (
            pick("عايز سماعة للسفر وقولي الضمان", "AIR", contains=["سنة", "1,400"]),
            add_air(),
        ),
        (
            pick(
                "هيدفون للمكالمات لحد ١١٠٠ بالشحن والاسترجاع",
                "LITE",
                contains=["١٤", "1,040"],
            ),
            add_lite(),
        ),
        (
            pick("بودز ميني بكام والتوصيل كام", "BUD", contains=["850", "50", "900"]),
            add_bud(),
        ),
        (policy("مصنعية الضمان كام ومدة الاسترجاع", "سنة", "١٤"), person("عايز موظف")),
        (policy("التوصيل عليه رسوم وفيه تقسيط؟", "50", "نقدًا"), reject("شكرا")),
        (policy("الشحن بكام وهل فيه استبدال وضمان", "50", "١٤", "سنة"), BUD),
        (AIR, policy("ينفع ارجعها وادفع كاش؟", "١٤", "نقدًا"), turn("تمام")),
        (BUD, policy("ضمانها قد إيه وهتوصل امتى؟", "سنة", "٥ أيام")),
        (
            LITE,
            turn(
                "عايزها بكرة وخايف تتأخر", objection="deadline", contains=["مقدرش أضمن"]
            ),
        ),
        (TRAVEL, policy("السماعة أصلية؟ والضمان إيه", "سنة", "إثبات أصالة")),
        (sold("بودز برو متاحة؟"), policy("ينفع أبدلها والضمان كام", "١٤", "سنة")),
        (
            PAIR,
            turn(
                "ضيف التاني وقولي الضمان", cart={"LITE": 1}, contains=["سنة", "1,040"]
            ),
        ),
        (
            CART,
            turn("الشحن بكام والضمان قد ايه", **UNCHANGED, contains=["1,400", "سنة"]),
        ),
        (
            turn(
                "سماعة لايت بكام وضمانها قد إيه وازاي أدفع",
                skus=["LITE"],
                contains=["990", "سنة", "نقدًا"],
            ),
            reject("هفكر"),
        ),
    ],
    "cart": [
        (CART, bag("خليها اتنين", 270000, AIR=2), bag("شيلها من السلة", None)),
        (CART, bag("خليها ٣", 405000, AIR=3), add_air("رجعها واحدة")),
        (CART, bag("عدل الكمية لـ 2", 270000, AIR=2)),
        (CART, bag("زود واحدة", 270000, AIR=2)),
        (CART, bag("امسحها", None)),
        (CART, bag("شيل سماعة إير", None)),
        (CART, bag("ضيف بودز ميني", 220000, AIR=1, BUD=1), add_air("شيل بودز ميني")),
        (CART, bag("ضيف سماعة لايت", 234000, AIR=1, LITE=1), add_lite("احذف الأول")),
        (CART, turn("خليها ٥٠ قطعة", **UNCHANGED), add_air("الإجمالي كام")),
        (CART, turn("شيل ساعة بالس", **UNCHANGED), add_air("السلة")),
        (bag("ضيف قطعتين بودز ميني", 175000, BUD=2), add_bud("خليها قطعة واحدة")),
        (
            bag("حط تلاتة سماعة لايت", 297000, LITE=3),
            bag("خليهم اتنين", 203000, LITE=2),
        ),
        (LITE, bag("ضيفلي اتنين", 203000, LITE=2)),
        (BUD, bag("حطلي ٣ قطع", 255000, BUD=3)),
        (AIR, bag("ضيف ٢", 270000, AIR=2)),
        (PAIR, bag("ضيف اتنين من التاني", 203000, LITE=2)),
        (CART, add_air("أكّد الطلب"), add_air("كام الإجمالي؟")),
        (add_bud("ضيف بودز ميني"), bag("شيلها", None), turn("طلباتي", kind="status")),
        (CART, turn("من الأول", **UNCHANGED), add_air("وريني السلة")),
        (CART, turn("الغي الطلب", **UNCHANGED, contains=["التجهيز"])),
    ],
    "consent": [
        (AIR, turn("لو ضيفها هتبقى بكام؟"), turn("تمام")),
        (BUD, turn("ينفع تحطها في السلة؟"), turn("تمام")),
        (AIR, turn("تمام؟")),
        (LITE, turn("ما تضيفش حاجة"), turn("ماشي")),
        (BUD, turn("مش عايز اشتري دلوقتي", kind="paused"), turn("تمام")),
        (AIR, turn("ضيفها لو عليها خصم")),
        (LITE, turn("بلاش تضيفها")),
        (BUD, turn("ضيف ٠ بودز ميني")),
        (AIR, turn("ضيف ٥١ سماعة إير")),
        (AIR, turn("ضيف موبايل مش موجود")),
        (CART, turn("متشيلهاش", **UNCHANGED)),
        (CART, turn("لو شيلها من السلة", **UNCHANGED)),
        (CART, turn("خليها اتنين؟", **UNCHANGED)),
        (CART, turn("بلاش تعدل الكمية لاتنين", **UNCHANGED)),
        (AIR, turn("ضيف سماعة إير أو بودز ميني")),
        (AIR, turn("كنت هقولك ضيفها بس غيرت رأيي")),
        (AIR, turn("هل أضيف سماعة إير")),
        (AIR, turn("ضيف سماعة إير لو سمحت استنى لحظة")),
        (AIR, turn("ضيف سماعة إير بشرط التوصيل مجاني")),
        (CART, turn("احذف سماعة إير لو ينفع", **UNCHANGED)),
    ],
    "service": [
        (sold("بودز برو موجودة؟"), turn("بلغني لما ترجع", tools=["subscribe_stock"])),
        (
            sold("عندكم بودز برو؟"),
            turn("نبهني", kind="watch"),
            turn("الغي التنبيه", tools=["stop_alert"]),
        ),
        (sold("بودز برو بكام"), turn("عرفني أول ما تتوفر", tools=["subscribe_stock"])),
        (
            sold("عايز بودز برو"),
            turn("ابعتلي لما ترجع", tools=["subscribe_stock"]),
            turn("بلاش تنبيه", tools=["stop_alert"]),
        ),
        (sold("بودز برو متوفرة؟"), turn("تمام"), add_bud("ضيف بودز ميني")),
        (AIR, clarify("بلغني لما تتوفر")),
        (AIR, reject("هفكر وارجعلك"), turn("تمام")),
        (LITE, reject("سيبني أفكر"), turn("أيوة")),
        (TRAVEL, reject("مش دلوقتي"), turn("تمام")),
        (AIR, reject("خلاص بلاش"), turn("تمام")),
        (BUD, reject("غيرت رأيي"), turn("تمام")),
        (AIR, reject("خلاص مش عايزها"), turn("تمام")),
        (TRAVEL, person("عايز أكلم حد")),
        (BUD, person("حولني لخدمة العملاء")),
        (LITE, person("ينفع حد من الفريق يكلمني؟")),
        (turn("طلبي فين؟", kind="status"), person("ممكن موظفة")),
        (turn("فين الأوردر بتاعي", kind="status"), person("محتاج الدعم")),
        (policy("الاستبدال ازاي", "١٤"), person("كلمني مع بني آدم")),
        (policy("لو المنتج بايظ", "سنة"), person("حولني لموظف")),
        (policy("التوصيل بياخد كام يوم", "٥ أيام"), person("كلم حد من خدمة العملاء")),
    ],
}

# Real catalog labels. One SKU (LG Pixel13) is sold out in this disposable shop.
LG = "LG Pixel13 Wireless Headphones"
ASUS = "ASUS Max14 Wireless Headphones"
Z17 = "Samsung Galaxy Z17"
X6 = "LG X6 Bluetooth Earbuds"


def missing(text):
    return turn(text, unavailable=LG, alternative_for=LG, contains=[LG, "نفد"])


def model(text, name):
    return pick(text, name, contains=[name])


CASES["catalog"] = [
    (
        missing("سماعة LG Pixel13 متاحة؟"),
        turn("بلغني لما ترجع", tools=["subscribe_stock"], contains=[LG]),
    ),
    (missing("عندكم سماعة LG Pixel13؟"), model("طب LG X6 موجودة؟", X6)),
    (missing("إل جي Pixel13 بكام؟"), person("عايز أكلم موظف")),
    (missing("سماعة LG Pixel 13 خلصت؟"), turn("تمام")),
    (missing("محتاج LG Pixel-13"), model("طب ASUS Max14", ASUS)),
    (missing("عندك Pixel13؟"), reject("هفكر")),
    (missing("سماعه LG Pixel١٣"), policy("والضمان", "12 شهر")),
    (
        missing("عندك LG Pixel13 Wireless Headphones؟"),
        turn("نبهني لما تتوفر", kind="watch"),
    ),
    (model("أسوس Max14 بكام", ASUS), turn("ضيفها", cart={ASUS: 1})),
    (model("ASUS Max 14 موجودة؟", ASUS), turn("ضيف اتنين", cart={ASUS: 2})),
    (model("سماعة LG X6 بكام", X6), missing("و LG Pixel13؟")),
    (model("عايز سامسونج Z17", Z17), turn("ضيف الأول", cart={Z17: 1})),
    (model("عندكم موبايل Samsung Galaxy Z17؟", Z17), turn("تمام", cart={Z17: 1})),
    (model("كاميرا LG Book16", "LG Book16 DSLR"), model("طب سماعة LG X6", X6)),
    (model("سماعات Sony Air1", "Sony Air1 Wireless Headphones"), reject("مش دلوقتي")),
    (
        model("موبايل Sony Air1", "Sony Air1 Pro 5G"),
        turn("ضيفها", cart={"Sony Air1 Pro 5G": 1}),
    ),
    (
        model("لاب توب Dell Pixel14", "Dell Pixel14 Ultrabook"),
        policy("ممكن أرجعه؟", "14 يوم"),
    ),
    (
        model("موبايل Apple Galaxy11", "Apple Galaxy11 Smartphone"),
        clarify("موبايل Apple Galaxy999 موجود؟"),
    ),
    (model("سماعات أسوس Max14", ASUS), turn("ضيف LG Pixel999", kind="clarify")),
    (model("سماعة LG X6", X6), turn("ضيف LG Pixel13", cart={}, unavailable=LG)),
]
