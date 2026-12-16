"""Download only the pinned weights and tokenizer files for optional local inference."""

import argparse
import hashlib
import os
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent / ".local/models"
MODELS = {
    "voice": ("openai/whisper-base", "e37978b90ca9030d5170a5c07aadb050351a65bb"),
    "clip": (
        "laion/CLIP-ViT-B-32-laion2B-s34B-b79K",
        "1a25a446712ba5ee05982a381eed697ef9b435cf",
    ),
    "dialogue": (
        "mlx-community/Qwen3-1.7B-4bit",
        "3b1b1768f8f8cf8351c712464f906e86c2b8269e",
    ),
}
FILES = {
    "config.json",
    "preprocessor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "generation_config.json",
    "model.safetensors",
    "model.safetensors.index.json",
    "special_tokens_map.json",
    "vocab.json",
    "merges.txt",
    "chat_template.jinja",
    "added_tokens.json",
}


def download(c, folder):
    repo, revision = MODELS[folder]
    base = "https://huggingface.co/"
    response = c.get(
        base + "api/models/" + repo + "/revision/" + revision + "?blobs=true"
    )
    response.raise_for_status()
    meta = response.json()
    files = [item for item in meta["siblings"] if item["rfilename"] in FILES]
    if (
        meta["sha"] != revision
        or not any(i["rfilename"] == "model.safetensors" for i in files)
        or sum(i["size"] for i in files) > 1_350_000_000
    ):
        raise ValueError("Unexpected snapshot")
    path = ROOT / folder
    path.mkdir(parents=True, exist_ok=True)
    for f in files:
        dest = path / f["rfilename"]
        expected = f.get("lfs", {}).get("sha256")
        if dest.name.endswith(".safetensors") and not expected:
            raise ValueError("Missing model checksum")
        if dest.exists() and dest.stat().st_size == f["size"]:
            with dest.open("rb") as fh:
                if (
                    not expected
                    or hashlib.file_digest(fh, "sha256").hexdigest() == expected
                ):
                    continue
        part = dest.with_suffix(dest.suffix + ".partial")
        checksum = hashlib.sha256()
        with c.stream(
            "GET", base + repo + "/resolve/" + revision + "/" + dest.name
        ) as r:
            r.raise_for_status()
            with part.open("wb") as out:
                for chunk in r.iter_bytes():
                    out.write(chunk)
                    checksum.update(chunk)
        if part.stat().st_size != f["size"] or (
            expected and checksum.hexdigest() != expected
        ):
            raise ValueError("Invalid download")
        os.replace(part, dest)
    print("Ready", folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", choices=MODELS.keys())
    with httpx.Client(timeout=90, follow_redirects=True) as client:
        for name in parser.parse_args().models:
            download(client, name)
