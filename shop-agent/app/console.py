"""Headless shopping conversation. Deliberately has no checkout or fulfilment command."""

from argparse import ArgumentParser
from secrets import token_urlsafe

from .chat import chat, history, open_session, session
from .config import Settings
from .db import Database
from .providers import resolve


def main():
    parser = ArgumentParser(description="Shop agent · type /exit to stop")
    parser.add_argument(
        "--trace",
        action="store_true",
        help="Show provider and read tools without credentials",
    )
    parser.add_argument("messages", nargs="*")
    args = parser.parse_args()
    cfg = Settings()
    db = Database(cfg.db)
    db.init(cfg)
    provider = resolve(cfg)
    with db.write() as c:
        key = open_session(c, "ar")
    print(
        cfg.brand_en,
        "·",
        provider.name + " / " + provider.model
        if provider
        else ("Local Qwen" if cfg.local_dialogue else "Local search"),
    )

    def ask(text):
        chat(db, cfg, key, text, token_urlsafe(16))
        with db.engine.connect() as c:
            s = session(c, key)
            last = history(c, s["id"])[-1]
            if last["role"] == "customer":
                print("Waiting for the support team.")
                return
            print(last["body"])
            d = last["data"]
            if d.get("source"):
                print("↳", d["source"])
            if args.trace:
                print(
                    "[",
                    d["engine"],
                    "|",
                    " → ".join(
                        dict.fromkeys(d["tools"] + d.get("actions", []) + [d["stage"]])
                    ),
                    "|",
                    ", ".join(d.get("skus", [])),
                    "]",
                )

    try:
        if args.messages:
            for text in args.messages:
                print("›", text)
                ask(text)
        else:
            while True:
                line = input("› ").strip()
                if line in ("/exit", "/quit"):
                    break
                if line:
                    ask(line[:1200])
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
