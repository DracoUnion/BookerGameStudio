"""OpenAIClient — LLM client layer, ported from ``BookerMarkdownTool/openai.py``.

Faithful to the reference's public API — ``call_llm``, ``call_llm_retry``,
``ask_chatgpt_retry``, ``call_vlm_retry``, ``call_llm_with_toolcall_retry``,
the tool-parameter schema helpers and ``dispatch_tools`` — so that every LLM
call site in this CLI routes through ``OpenAIClient``'s functions.

Two deliberate adaptations from the reference, both documented:

* The transport is **standard-library ``urllib``** (OpenAI-compatible REST)
  instead of the ``openai`` SDK, so the package stays dependency-free. Set the
  endpoint with the global ``-H/--host`` and ``-k/--key``; requests are
  non-streaming (the ``stream`` flag is accepted for API parity but a single
  completion request is made).
* The tool-call loop omits ``ctx_compact`` context-compaction (a no-op here).

``from_args`` reads the same fields the reference does, so the global LLM
arguments on the top-level parser line up with BookerMarkdownTool.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

#: Default OpenAI-compatible endpoint when ``-H/--host`` is not given.
DEFAULT_BASE_URL = "https://api.openai.com/v1"

#: Request body caps and repetition guards (from the reference).
_BODY_LIMIT = 128_000_000
NO_THINK_EXTRA_BODY = {
    "reasoning_effort": "none",
    "chat_template_kwargs": {
        "enable_thinking": False, "thinking_mode": "off",
        "reasoning_effort": "none", "reasoning_strength": "none",
    },
}


class LLMError(Exception):
    """A model request failed (auth, quota, shape, transport, size)."""


def get_msgs_text(msgs: List[dict]) -> str:
    """The most recent message's text content (for logging / digests)."""
    for m in reversed(msgs):
        cont = m.get("content")
        if isinstance(cont, str):
            return cont
        if isinstance(cont, list):
            for it in cont:
                if it.get("type") == "text":
                    return it.get("text", "")
    return ""


def _ensure_utf8(text: str) -> str:
    return text.encode("utf-8", "ignore").decode("utf-8", "ignore")


def repl_ins_token(msgs: List[dict]) -> List[dict]:
    """Rewrite ``<|name|>`` to ``</name/>`` so the model keeps instruction tokens intact."""
    pat = re.compile(r"<\|([\w\-\.]+)\|>")

    def _fix(s: str) -> str:
        return _ensure_utf8(pat.sub(r"</\1/>", s))

    for m in msgs:
        cont = m.get("content")
        if isinstance(cont, str):
            m["content"] = _fix(cont)
        elif isinstance(cont, list):
            for it in cont:
                if it.get("type") == "text":
                    it["text"] = _fix(it.get("text", ""))
    return msgs


def dispatch_tools(tool_dict: Dict[str, Callable], name: str, args: Dict[str, Any]):
    """Invoke ``tool_dict[name]`` by name; return ``(result, traceback_str)``."""
    try:
        return tool_dict[name](**args), ""
    except KeyboardInterrupt:
        raise
    except Exception:
        import traceback
        return None, traceback.format_exc()


def _post_json(url: str, payload: dict, *, headers: Dict[str, str], timeout: float):
    """POST *payload* as JSON; return ``(status, body_bytes)``. Never raises on 4xx/5xx."""
    data = json.dumps(payload).encode("utf-8")
    if len(data) > _BODY_LIMIT:
        raise LLMError(f"request exceeds {_BODY_LIMIT // 1000000} MB")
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


class OpenAIClient:
    """OpenAI-compatible client: chat / vision / text-to-image / tool loop.

    A stdlib port of ``BookerMarkdownTool.openai.OpenAIClient`` with the same
    public method surface, so LLM call sites are unchanged in shape.
    """

    def __init__(self, api_key=None, base_url=None,
                 user_agent="claude-cli/2.1.41 (external, cli)",
                 stream=False, timeout=120.0, rpre="", no_think=False) -> None:
        self.api_key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.user_agent = user_agent
        self.stream = stream
        self.timeout = timeout
        self.rpre = rpre
        self.no_think = no_think

    @classmethod
    def from_args(cls, args) -> "OpenAIClient":
        """Build a client from the global CLI arguments (same fields as the reference)."""
        return cls(
            api_key=getattr(args, "key", None),
            base_url=getattr(args, "host", None),
            user_agent=getattr(args, "user_agent", "claude-cli/2.1.41 (external, cli)"),
            stream=not getattr(args, "no_stream", False),
            timeout=getattr(args, "read_timeout", 120),
            rpre=getattr(args, "repetition_regex", ""),
            no_think=getattr(args, "no_think", False),
        )

    # ── helpers ────────────────────────────────────────────
    def _headers(self) -> Dict[str, str]:
        h = {"User-Agent": self.user_agent}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def check_model_repetition(self, text: str) -> None:
        if self.rpre and re.search(self.rpre, text):
            raise LLMError("model repetition detected")

    def _build_extra_body(self, extra_body: Any) -> dict:
        extra_body = extra_body or {}
        if isinstance(extra_body, str):
            extra_body = json.loads(extra_body)
        if self.no_think:
            extra_body.update(NO_THINK_EXTRA_BODY)
        return extra_body

    # ── chat ───────────────────────────────────────────────
    def call_llm(self, msgs, model_name, *, temp=None, top_p=None,
                 frequency_penalty=None, presence_penalty=None,
                 max_tokens=None, extra_body=None):
        """One completion. ``msgs`` may be a plain string; returns the answer text."""
        if isinstance(msgs, str):
            msgs = [{"role": "user", "content": msgs}]
        msgs = repl_ins_token(msgs)
        extra_body = self._build_extra_body(extra_body)
        payload = {
            "model": model_name,
            "messages": msgs,
            "temperature": temp,
            "top_p": top_p,
            "frequency_penalty": frequency_penalty,
            "presence_penalty": presence_penalty,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if extra_body:
            payload["extra_body"] = extra_body
        status, body = _post_json(
            self.base_url + "/chat/completions", payload,
            headers=self._headers(), timeout=self.timeout)
        if status != 200:
            raise LLMError(f"completion failed (HTTP {status}): "
                           f"{body[:300].decode('utf-8', 'replace')}")
        data = json.loads(body.decode("utf-8"))
        choice = (data.get("choices") or [{}])[0]
        ans = (choice.get("message") or {}).get("content")
        if not ans:
            raise LLMError(f"empty reply: {data}")
        ans = re.sub(r"</([\w\-\.]+)/>", r"<|\1|>", ans)
        ans = re.sub(r" thinking[\s\S]+? response", "", ans)
        self.check_model_repetition(ans)
        return ans.strip()

    def call_llm_retry(self, msgs, model_name, *, retry=10, temp=None, top_p=None,
                       frequency_penalty=None, presence_penalty=None,
                       max_tokens=None, extra_body=None, parse_output=None):
        """Retry transient failures; apply ``parse_output`` to the final answer."""
        last: Optional[Exception] = None
        for i in range(max(1, retry)):
            try:
                res = self.call_llm(
                    msgs, model_name, temp=temp, top_p=top_p,
                    frequency_penalty=frequency_penalty, presence_penalty=presence_penalty,
                    max_tokens=max_tokens, extra_body=extra_body)
                return parse_output(res) if parse_output else res
            except KeyboardInterrupt:
                raise
            except Exception as ex:
                last = ex
                if i == retry - 1:
                    raise
        raise last if last is not None else LLMError("completion failed")

    def ask_chatgpt_retry(self, ques, model_name, args, parse_output=None):
        """Convenience: one text question using the global sampling args."""
        return self.call_llm_retry(
            ques, model_name, retry=args.retry, temp=args.temp,
            top_p=getattr(args, "top_p", None),
            frequency_penalty=getattr(args, "frequency_penalty", None),
            presence_penalty=getattr(args, "presence_penalty", None),
            max_tokens=getattr(args, "max_tokens", None),
            extra_body=getattr(args, "extra_body", None), parse_output=parse_output)

    def call_vlm_retry(self, img: bytes, ques: str, model_name, args, parse_output=None):
        """One-image vision question (mirrors the reference signature)."""
        return self.call_vlm_multi_retry([img], ques, model_name, args, parse_output)

    def call_vlm_multi_retry(self, imgs: List[bytes], ques: str, model_name, args,
                            parse_output=None):
        """Vision question with up to N images, each base64-embedded as image_url."""
        content: List[dict] = [{"type": "text", "text": ques}]
        for raw in imgs:
            content.append({"type": "image_url",
                           "image_url": {"url": "data:image/png;base64," + base64.b64encode(raw).decode()}})
        msgs = [{"role": "user", "content": content}]
        return self.call_llm_retry(
            msgs, model_name, retry=args.retry, temp=args.temp,
            top_p=getattr(args, "top_p", None),
            frequency_penalty=getattr(args, "frequency_penalty", None),
            presence_penalty=getattr(args, "presence_penalty", None),
            max_tokens=getattr(args, "max_tokens", None),
            extra_body=getattr(args, "extra_body", None), parse_output=parse_output)

    # ── tool-call loop (pattern b) ─────────────────────────
    def call_llm_with_toolcall_retry(self, msgs, model_name, tool_defs, tool_dict, *,
                                     tool_finish_name="", retry=10, temp=None,
                                     top_p=None, frequency_penalty=None,
                                     presence_penalty=None, max_tokens=None,
                                     extra_body=None, parse_output=None):
        """Open-ended tool loop: call tools until ``tool_finish_name`` fires."""
        if isinstance(msgs, str):
            msgs = [{"role": "user", "content": msgs}]
        msgs = repl_ins_token(msgs)
        extra_body = self._build_extra_body(extra_body)
        nudge = 0
        ans = ""
        while True:
            payload = {"model": model_name, "messages": msgs, "temperature": temp,
                      "top_p": top_p, "max_tokens": max_tokens, "stream": False,
                      "tools": tool_defs, "tool_choice": "auto"}
            if extra_body:
                payload["extra_body"] = extra_body
            status, body = _post_json(self.base_url + "/chat/completions", payload,
                                      headers=self._headers(), timeout=self.timeout)
            if status != 200:
                raise LLMError(f"tool-call completion failed (HTTP {status})")
            data = json.loads(body.decode("utf-8"))
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            ans = msg.get("content") or ""
            msgs.append({"role": "assistant", "content": ans, "tool_calls": tool_calls})
            if not tool_calls:
                if not tool_finish_name:
                    break
                msgs.append({"role": "user", "content":
                             f"你已给出回复，但尚未调用 `{tool_finish_name}`；若完成请调用它结束。"})
                if nudge >= 5:
                    break
                nudge += 1
                continue
            nudge = 0
            finished = False
            for tc in tool_calls:
                fn = tc["function"]
                if fn["name"] == tool_finish_name:
                    finished = True
                    break
                res, err = dispatch_tools(tool_dict, fn["name"],
                                           json.loads(fn.get("arguments") or "{}"))
                msgs.append({"role": "tool", "tool_call_id": tc.get("id", ""),
                             "content": (err if err else json.dumps(res, ensure_ascii=False))[:50_000]})
            if finished:
                break
        ans = re.sub(r" thinking[\s\S]+? response", "", ans)
        return parse_output(ans) if parse_output else ans

    # ── text-to-image / image-to-image ─────────────────────
    def call_tti(self, text: str, model_name: str, size: str = "1024x1024") -> bytes:
        payload = {"model": model_name, "prompt": text, "size": size, "n": 1}
        status, body = _post_json(self.base_url + "/images/generations", payload,
                                  headers=self._headers(), timeout=self.timeout)
        if status != 200:
            raise LLMError(f"image generation failed (HTTP {status})")
        data = json.loads(body.decode("utf-8"))
        item = (data.get("data") or [{}])[0]
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        if item.get("url"):
            return urllib.request.urlopen(item["url"], timeout=self.timeout).read()
        raise LLMError("image API returned no data")

    def call_tti_retry(self, text: str, model_name: str, size: str = "1024x1024",
                      retry=10, nothrow=True) -> Optional[bytes]:
        for i in range(max(1, retry)):
            try:
                return self.call_tti(text, model_name, size)
            except KeyboardInterrupt:
                raise
            except Exception as ex:
                if i == retry - 1 and not nothrow:
                    raise


# ── tool-parameter schema helpers (from the reference, pydantic-free) ──────

def base_schema(typ: str, desc: str, **extra) -> Dict[str, Any]:
    return {"type": typ, "description": desc, **extra}


def func_schema(name: str, desc: str, params: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "function",
            "function": {"name": name, "description": desc, "parameters": params}}


def params_schema(required: List[str] = (), **props) -> Dict[str, Any]:
    return {"type": "object", "required": list(required), "properties": props}


def model_schema(model, desc: str) -> Dict[str, Any]:
    """Object schema from a dict of fields (pydantic models would use ``.schema()``)."""
    props = {k: base_schema("string", f"{k} field") for k in (model or {})}
    return {**params_schema(**props), "description": desc}


def str_list_schema(desc: str) -> Dict[str, Any]:
    return base_schema("array", desc, items={"type": "string"})


def str_str_map_schema(desc: str) -> Dict[str, Any]:
    return base_schema("object", desc, additionalProperties={"type": "string"})


class ToolsMixin:
    """Standard tool_* methods + OpenAI function definitions (stdlib subset)."""

    _TOOL_PARAMS: Dict[str, Dict[str, Any]] = {
        "tool_print": params_schema(required=["text"], text=base_schema("string", "要打印的信息")),
        "tool_finish": params_schema(),
    }

    def __init__(self) -> None:
        self.pj_dir = "."

    def tool_print(self, text: str):
        print(text)
        return True

    def tool_finish(self):
        """End the tool loop."""

    def get_tool_dict(self) -> Dict[str, Callable]:
        return {n: getattr(self, n) for n in dir(self)
                if n.startswith("tool_") and callable(getattr(self, n))}

    @staticmethod
    def _clean_doc(doc: Optional[str]) -> str:
        return " ".join(l.strip() for l in (doc or "").splitlines() if l.strip())

    def get_tool_defs(self) -> List:
        return [func_schema(getattr(self, n).__name__,
                           self._clean_doc(getattr(self, n).__doc__), params)
                for n, params in self._TOOL_PARAMS.items()]
