"""Minimal client for OpenRouter's Decisions API. Free models only, by construction."""

from __future__ import annotations

import base64
import http.client
import json
import os
import threading
import time

FLASH = "perplexity/pplx-decider-flash-v1.3:free"
_local = threading.local()


class NotFree(RuntimeError):
    pass


def ask(model: str, text: str, jpeg: bytes | None, questions: dict, timeout: float = 5) -> dict:
    """Returns {ok, status, ms, answers | error}. Keeps one connection per thread."""
    if not model.endswith(":free"):
        raise NotFree(f"{model} is not a :free model")
    state: list | str = text
    if jpeg:
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        state = [text, {"type": "image_url", "image_url": {"url": url}}]
    body = json.dumps({"model": model, "questions": questions, "state": state})
    t0 = time.monotonic()
    try:
        conn = getattr(_local, "conn", None)
        if conn is None:
            conn = _local.conn = http.client.HTTPSConnection("openrouter.ai", timeout=timeout)
        conn.request("POST", "/api/v1/decisions", body, {
            "Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"], "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
    except (OSError, http.client.HTTPException) as e:
        _local.conn = None
        return {"ok": False, "status": 0, "ms": (time.monotonic() - t0) * 1e3, "error": repr(e)}
    ms = (time.monotonic() - t0) * 1e3
    if r.status != 200:
        return {"ok": False, "status": r.status, "ms": ms, "error": raw[:300].decode("utf8", "replace")}
    d = json.loads(raw)
    if (d.get("usage") or {}).get("cost"):
        raise NotFree(f"{model} charged {d['usage']['cost']}")
    return {"ok": True, "status": 200, "ms": ms, "answers": d["answers"]}
