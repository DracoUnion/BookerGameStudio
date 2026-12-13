"""LLM client layer (the ``openai.py`` analogue in the reference architecture).

Standard-library only (``urllib``), keeping the package's zero-dependency promise.
Two layers:

* :func:`chat_completion` / :func:`chat_completion_retry` — a generic
  OpenAI-compatible text-completion client.
* :func:`ask_minimax` — a MiniMax M4 client mirroring the original
  ``harness/cli/lib/minimax.mjs`` (regions, PNG frame validation, opt-in
  gating, body-size limit, error handling). This is what ``bgs art critique``
  uses to turn game screenshots into a written art critique.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import urllib.error
import urllib.request
from pathlib import Path

#: MiniMax M4 endpoints and request limits (from the original minimax.mjs).
MINIMAX_MODEL = "MiniMax-M4"
MINIMAX_REGIONS = {"global": "https://api.minimax.io", "cn": "https://api.minimax.cn"}
BODY_LIMIT = 128_000_000          # 128 MB hard cap on a request body
_MAX_IMAGES = 200
_MAX_PNG_BYTES = 10_000_000      # one frame up to 10 MB

_PNG_SIG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"


class LLMError(Exception):
    """A model request failed (auth, quota, shape, transport, size)."""


def _http_post_json(url: str, payload: dict, *, headers: dict, timeout: float = 300.0):
    """POST *payload* as JSON; return ``(status, body_bytes)``.

    Never raises on an HTTP error status — the caller inspects the code so it
    can surface a friendly hint instead of a raw exception.
    """
    data = json.dumps(payload).encode("utf-8")
    if len(data) > BODY_LIMIT:
        raise LLMError(f"request exceeds {BODY_LIMIT // 1000000} MB; shorten the prompt or reduce the frames")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for key, value in headers.items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except urllib.error.URLError as error:
        raise LLMError(f"connection failed or timed out ({error.reason})") from error


def _screenshot_png(path: str, index: int) -> dict:
    """Validate and base64-embed one local PNG frame, like the original."""
    invalid = LLMError(f"MiniMax image {index + 1} must be a regular local PNG up to 10 MB")
    entry = Path(path)
    if not entry.is_file() or entry.stat().st_size > _MAX_PNG_BYTES:
        raise invalid
    raw = entry.read_bytes()
    if (
        len(raw) != entry.stat().st_size
        or len(raw) < 57
        or raw[: len(_PNG_SIG)] != _PNG_SIG
        or raw[-12:] != _PNG_END
    ):
        raise invalid
    width, height = struct.unpack(">II", raw[16:24])
    if not width or not height or max(width, height) > 200 * min(width, height):
        raise LLMError(
            f"MiniMax image {index + 1} needs positive dimensions and an aspect ratio no wider or taller than 200:1")
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(raw).decode()}}


# ---------------------------------------------------------------------------
# Generic OpenAI-compatible client
# ---------------------------------------------------------------------------


def chat_completion(
    messages: list[dict],
    *,
    model: str,
    api_key: str,
    base_url: str,
    timeout: float = 300.0,
) -> dict:
    """One text completion against an OpenAI-compatible ``/chat/completions``.

    Returns the parsed response dict. Raises :class:`LLMError` on transport or
    HTTP failure.
    """
    if not api_key:
        raise LLMError("an API key is required")
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {"model": model, "stream": False, "messages": messages}
    status, body = _http_post_json(url, payload, headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout)
    if status != 200:
        raise LLMError(f"completion failed (HTTP {status}): {body[:300].decode('utf-8', 'replace')}")
    return json.loads(body.decode("utf-8"))


def chat_completion_retry(
    messages: list[dict], *, model: str, api_key: str, base_url: str,
    attempts: int = 3, timeout: float = 300.0,
) -> dict:
    """Retry transient failures (5xx / connection errors) up to *attempts*."""
    last: LLMError | None = None
    for _ in range(max(1, attempts)):
        try:
            return chat_completion(messages, model=model, api_key=api_key, base_url=base_url, timeout=timeout)
        except LLMError as error:
            last = error
            text = str(error)
            if "HTTP 5" not in text and "connection failed" not in text:
                raise
    raise last if last is not None else LLMError("completion failed")


# ---------------------------------------------------------------------------
# MiniMax M4 client (used by ``bgs art critique``)
# ---------------------------------------------------------------------------


def ask_minimax(
    prompt: str,
    images: list[str] | None = None,
    *,
    yes: bool = True,
    env: dict | None = None,
    model: str = MINIMAX_MODEL,
) -> dict:
    """One opted-in MiniMax M4 chat call over the frames in *images*.

    Mirrors the original: never runs without ``yes`` (a paid call), requires
    a key, embeds up to 200 validated PNGs, enforces the body cap, and rejects
    a truncated or off-model answer. Returns ``{"model", "text"}``.
    """
    if yes is not True:
        raise LLMError("MiniMax sends the prompt and selected images to a paid API. Confirm with --yes.")
    env = os.environ if env is None else env
    key = (env.get("MINIMAX_API_KEY") or "").strip()
    if not key:
        raise LLMError("Set MINIMAX_API_KEY to a MiniMax API key.")
    region = (env.get("MINIMAX_REGION") or "global").strip()
    if region not in MINIMAX_REGIONS:
        raise LLMError("MINIMAX_REGION must be global or cn.")
    if not str(prompt).strip():
        raise LLMError("MiniMax needs a non-empty prompt.")
    images = list(images or [])
    if len(images) > _MAX_IMAGES:
        raise LLMError(f"MiniMax takes up to {_MAX_IMAGES} PNG images.")

    content: list[dict] = [{"type": "text", "text": prompt}]
    size = len(prompt.encode("utf-8"))
    for i, file in enumerate(images):
        shot = _screenshot_png(file, i)
        size += len(shot["image_url"]["url"])
        if size > BODY_LIMIT:
            raise LLMError("request exceeds 128 MB. Send fewer or smaller frames.")
        content.append(shot)

    payload = {"model": model, "stream": False, "reasoning_split": True,
               "messages": [{"role": "user", "content": content}]}
    status, body = _http_post_json(
        MINIMAX_REGIONS[region] + "/v1/chat/completions",
        payload, headers={"Authorization": f"Bearer {key}"})
    if status != 200:
        hint = ("check the API key, region and M4 access" if status in (401, 403)
                else "check quota and wait before retrying" if status == 429
                else "check M4 access, input size and the request in the MiniMax console")
        raise LLMError(f"MiniMax failed (HTTP {status}). {hint}.")
    try:
        data = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        raise LLMError("MiniMax returned invalid JSON. Check the request in the MiniMax console.")

    if data.get("error") or (data.get("base_resp") or {}).get("status_code"):
        raise LLMError("MiniMax returned an error payload. Check the request in the MiniMax console.")
    if data.get("model") and data["model"] != model:
        raise LLMError("MiniMax returned a different model. Check M4 availability.")
    choice = (data.get("choices") or [{}])[0]
    text = choice.get("message", {}).get("content")
    finish = choice.get("finish_reason")
    if finish == "length" or not isinstance(text, str) or not text.strip():
        raise LLMError("MiniMax returned no complete final answer. Shorten the request or split the review.")
    if finish and finish != "stop":
        raise LLMError("MiniMax returned no complete final answer. Check the request in the MiniMax console.")
    return {"model": model, "text": text.strip()}
