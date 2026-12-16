"""Replay a merchant-approved, anonymized conversation bank in disposable shops."""

import json
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .catalog import parse_csv, replace, validate_articles
from .chat import chat, history, open_session, session
from .config import Settings
from .db import Database, shop


def evaluate(cases, cfg, folder=None):
    db = Database(cfg.db)
    try:
        db.init(cfg)
        if folder:
            products = parse_csv((folder / "products.csv").read_text())
            docs = validate_articles(
                json.loads((folder / "knowledge.json").read_text())
            )
            with db.write() as c:
                replace(c, products, "evaluation")
                c.execute(shop.update().values(knowledge=docs))
        for case in cases:
            with db.write() as c:
                key = open_session(c, case.get("lang", "ar"))
            for i, turn in enumerate(case["turns"], 1):
                chat(db, cfg, key, turn["text"], uuid4().hex)
                with db.engine.connect() as c:
                    s = session(c, key)
                    m = history(c, s["id"])[-1]
                d = m["data"]
                actual = {
                    k: d.get(k)
                    for k in ("kind", "stage", "objection", "skus", "engine")
                }
                actual["cart"] = s["cart"]
                actual["tools"] = list(
                    dict.fromkeys(d.get("tools", []) + d.get("actions", []))
                )
                failed = []
                for field, wanted in turn["expect"].items():
                    if field == "tools":
                        ok = set(wanted) <= set(actual["tools"])
                    elif field == "contains":
                        ok = all(x in m["body"] for x in wanted)
                    else:
                        ok = field in actual and actual[field] == wanted
                    if not ok:
                        failed.append(field)
                yield {"case": case["name"], "turn": i, **actual, "failed": failed}
    finally:
        db.engine.dispose()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("bank", type=Path)
    parser.add_argument(
        "--catalog", type=Path, help="Folder with products.csv and knowledge.json"
    )
    parser.add_argument(
        "--configured-provider",
        action="store_true",
        help="Allow sending approved scenarios to the configured provider",
    )
    args = parser.parse_args()
    with TemporaryDirectory() as path:
        cfg = Settings(
            db="sqlite:///" + path + "/evaluation.sqlite",
            demo=not args.catalog,
            repository_data=None,
            staff="evaluation",
            provider=Settings.provider if args.configured_provider else "local",
            embeddings=False,
            local_dialogue=Settings.local_dialogue if args.configured_provider else "",
            hook_url="",
            wa_id="",
            ig_id="",
            payment_url="",
            media_url="",
        )
        results = list(evaluate(json.loads(args.bank.read_text()), cfg, args.catalog))
        for r in results:
            print(json.dumps(r, ensure_ascii=False))
        failures = sum(bool(r["failed"]) for r in results)
        print(f"{len(results) - failures}/{len(results)} turns matched")
        raise SystemExit(int(bool(failures)))


if __name__ == "__main__":
    main()
