"""Optional offline models. Avoid network and custom model code at inference."""

import io
import subprocess
import threading
from functools import lru_cache

from fastapi import HTTPException
from PIL import Image

from .media import decode, photo
from .retrieval import terms
from .search import ranked

lock = threading.Lock()
opts = {"local_files_only": True, "trust_remote_code": False}


@lru_cache(maxsize=2)
def load(folder, kind):
    import torch

    torch.set_num_threads(3)
    if kind == "audio":
        from transformers import WhisperForConditionalGeneration as Model
        from transformers import WhisperProcessor as Processor
    else:
        from transformers import CLIPModel as Model
        from transformers import CLIPProcessor as Processor
    return Processor.from_pretrained(folder, **opts), Model.from_pretrained(
        folder, use_safetensors=True, **opts
    ).eval()


def transcribe(folder, data, lang):
    import numpy as np
    import torch

    raw = decode(data)
    if not (
        raw.startswith(
            (
                b"OggS",
                b"RIFF",
                b"ID3",
                b"\x1aE\xdf\xa3",
                b"\xff\xfb",
                b"\xff\xf3",
                b"fLaC",
            )
        )
        or raw[4:8] == b"ftyp"
    ):
        raise HTTPException(422, "audio")
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            "pipe",
            "-threads",
            "1",
            "-i",
            "pipe:0",
            "-vn",
            "-t",
            "30",
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            "16000",
            "pipe:1",
        ],
        check=False,
        input=raw,
        capture_output=True,
        timeout=8,
    )
    samples = np.frombuffer(result.stdout, dtype=np.float32)
    if (
        result.returncode
        or not 3200 <= len(samples) < 480000
        or not np.isfinite(samples).all()
        or np.max(np.abs(samples)) < 0.004
    ):
        raise HTTPException(422, "audio length")
    processor, model = load(folder, "audio")
    with torch.inference_mode():
        batch = processor(
            samples.copy(),
            sampling_rate=16000,
            return_tensors="pt",
            return_attention_mask=True,
        )
        output = model.generate(
            **batch,
            language=lang,
            task="transcribe",
            max_new_tokens=140,
            do_sample=False,
        )
        text = processor.batch_decode(output, skip_special_tokens=True)[0].strip()
        if not text:
            raise HTTPException(422, "audio")
        return text[:400]


def as_tensor(features):
    import torch

    if hasattr(features, "pooler_output"):
        features = features.pooler_output
    return torch.nn.functional.normalize(features.float(), dim=-1)


def image_vector(folder, data):
    import torch

    processor, model = load(folder, "image")
    clean = Image.open(io.BytesIO(decode(photo(data))))
    with torch.inference_mode():
        batch = processor(images=clean, return_tensors="pt")
        return as_tensor(model.get_image_features(**batch))[0].tolist()


@lru_cache(maxsize=256)
def text_vectors(folder, strings):
    import torch

    processor, model = load(folder, "image")
    with torch.inference_mode():
        batch = processor(
            text=list(strings),
            padding=True,
            truncation=True,
            max_length=77,
            return_tensors="pt",
        )
        return as_tensor(model.get_text_features(**batch))


def recognize(folder, data, items, refs):
    import torch

    vector = torch.tensor(image_vector(folder, data))
    scored = []
    for start in range(0, len(items), 32):
        batch = items[start : start + 32]
        prompts = tuple(
            "a product photo of "
            + p["en"]
            + " "
            + p["description_en"][:150]
            + " "
            + " ".join(w for w in p["tags"].split() if w.isascii())
            for p in batch
        )
        scores = (text_vectors(folder, prompts) @ vector).tolist()
        for p, score in zip(batch, scores, strict=True):
            ref = refs.get(p["sku"])
            if ref and len(ref) == len(vector):
                match = float(torch.dot(vector, torch.tensor(ref)))
                score = max(score, match * 0.55)
            scored.append((score, p))
    scored.sort(key=lambda x: (-x[0], x[1]["price"]))
    if not scored:
        return []
    cutoff = max(0.16, scored[0][0] - 0.045)
    return [p for score, p in scored if score >= cutoff][:3]


def offline(cfg, kind, data, lang, items, refs):
    with lock:
        try:
            if kind == "audio":
                text = transcribe(cfg.local_speech, data, lang)
                picks = ranked(items, terms(text))[:3]
            else:
                picks = recognize(
                    cfg.local_visual, data, [p for p in items if p["stock"]], refs
                )
                text = picks[0][lang] if picks else ""
            return {
                "text": text,
                "skus": [p["sku"] for p in picks],
                "engine": "whisper" if kind == "audio" else "clip",
            }
        except (
            ImportError,
            OSError,
            ValueError,
            RuntimeError,
            subprocess.TimeoutExpired,
        ) as exc:
            raise HTTPException(503, "media unavailable") from exc
