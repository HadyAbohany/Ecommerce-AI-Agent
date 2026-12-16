"""Bounded on-device interpretation. No inventory, payment or write authority."""

import atexit
import json
import os
import select
import subprocess
import sys
import threading
from pathlib import Path

lock = threading.Lock()
worker = None


def stop():
    global worker
    if worker and worker.poll() is None:
        worker.terminate()
        try:
            worker.wait(2)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait()
    worker = None


atexit.register(stop)


def interpret(cfg, text, context, tone):
    from .retrieval import redact

    global worker
    request = {
        "message": redact(text)[:360],
        "last_topic": context.get("uses", []),
        "style": tone,
    }
    with lock:
        try:
            if worker is None or worker.poll() is not None:
                worker = subprocess.Popen(
                    [
                        cfg.inference_python or sys.executable,
                        "-u",
                        str(Path(__file__).with_name("interpret.py")),
                        cfg.local_dialogue,
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    env={
                        "PATH": os.environ.get("PATH", ""),
                        "HOME": os.environ.get("HOME", ""),
                        "HF_HUB_OFFLINE": "1",
                        "TOKENIZERS_PARALLELISM": "false",
                        "PYTHONUTF8": "1",
                    },
                )
            worker.stdin.write(json.dumps(request) + "\n")
            worker.stdin.flush()
            if not select.select([worker.stdout], [], [], 14)[0]:
                raise TimeoutError
            data = json.loads(worker.stdout.readline())
            if not isinstance(data, dict):
                raise TypeError
            return data
        except (TypeError, OSError, ValueError):
            stop()
            return None
