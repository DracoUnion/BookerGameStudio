"""OpenAIClient — LLM client layer, ported from ``BookerMarkdownTool/openai.py``.

Drives the ``openai`` SDK directly (chat / vision / text-to-image / image-edit /
tool loop). Every LLM call site in this CLI routes through ``OpenAIClient``'s
functions. The public method surface matches the reference so call sites are
unchanged; ``from_args`` reads the same fields, which are supplied by the
global LLM arguments on the top-level parser.

Testability: the SDK instance is built through the module-level
:func:`build_openai_client` factory (patchable); the default constructs a real
``openai.OpenAI`` client.
"""

from __future__ import annotations

import base64
import copy
import json
import re
import traceback
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional

import openai

#: Default OpenAI-compatible endpoint when ``-H/--host`` is not given.
DEFAULT_BASE_URL = "https://api.openai.com/v1"
NO_THINK_EXTRA_BODY = {
    "reasoning_effort": "none",
    "chat_template_kwargs": {
        "enable_thinking": False, "thinking_mode": "off",
        "reasoning_effort": "none", "reasoning_strength": "none",
    },
}


class LLMError(Exception):
    """A model request failed after retries (auth, quota, shape, transport)."""


def build_openai_client(api_key, base_url, user_agent, timeout):
    """Build the SDK client. Patchable in tests; default is a real openai.OpenAI."""
    return openai.OpenAI(
        base_url=base_url,
        api_key=api_key,
        default_headers={"User-Agent": user_agent},
        timeout=timeout,
    )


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
        return None, traceback.format_exc()


class OpenAIClient:
    """OpenAI-compatible client: chat / vision / text-to-image / tool loop.

    A port of ``BookerMarkdownTool.openai.OpenAIClient`` using the ``openai``
    SDK, with the same public method surface.
    """

    def __init__(self, api_key=None, base_url=None,
                 user_agent="claude-cli/2.1.41 (external, cli)",
                 stream=False, timeout=None, rpre="", no_think=False) -> None:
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
        try:
            timeout = openai.Timeout(
                read=getattr(args, "read_timeout", 120),
                connect=getattr(args, "conn_timeout", 60),
                write=None, pool=None,
            )
        except Exception:
            timeout = getattr(args, "read_timeout", 120)
        return cls(
            api_key=getattr(args, "key", None),
            base_url=getattr(args, "host", None),
            user_agent=getattr(args, "user_agent", "claude-cli/2.1.41 (external, cli)"),
            stream=not getattr(args, "no_stream", False),
            timeout=timeout,
            rpre=getattr(args, "repetition_regex", ""),
            no_think=getattr(args, "no_think", False),
        )

    # ── helpers ────────────────────────────────────────────
    def _build_client(self):
        return build_openai_client(self.api_key, self.base_url, self.user_agent, self.timeout)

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
        sdk = self._build_client()
        res = sdk.chat.completions.create(
            messages=msgs, model=model_name,
            temperature=temp, top_p=top_p,
            frequency_penalty=frequency_penalty, presence_penalty=presence_penalty,
            max_tokens=max_tokens, extra_body=extra_body or None,
            stream=self.stream)
        if self.stream:
            ans, _rc = self.collect_stream_content(res)
        else:
            ans = res.choices[0].message.content
            self.check_model_repetition(ans or "")
        if not ans:
            raise LLMError(f"empty reply: {res}")
        ans = re.sub(r"</([\w\-\.]+)/>", r"<|\1|>", ans)
        ans = re.sub(r" thinking[\s\S]+? response", "", ans)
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
                    raise LLMError(f"model call failed after {retry} retries: {ex}") from ex
        raise LLMError(f"model call failed after {retry} retries: {last}")

    def ask_chatgpt_retry(self, ques, model_name, args, parse_output=None):
        """One text question using the global sampling args (``-tm``, ``-r`` …)."""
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
        return self.ask_chatgpt_retry(
            [{"role": "user", "content": content}], model_name, args, parse_output)

    # ── tool-call loop (pattern b) ─────────────────────────
    def call_llm_with_toolcall_retry(self, msgs, model_name, tool_defs, tool_dict, *,
                                     tool_finish_name="", history_fname="", retry=10,
                                     temp=None, top_p=None, frequency_penalty=None,
                                     presence_penalty=None, max_tokens=None,
                                     extra_body=None, parse_output=None):
        """Open-ended tool loop: call tools until ``tool_finish_name`` fires."""
        if isinstance(msgs, str):
            msgs = [{"role": "user", "content": msgs}]
        msgs = repl_ins_token(msgs)
        extra_body = self._build_extra_body(extra_body)
        sdk = self._build_client()
        nudge = 0
        ans = ""
        while True:
            last: Optional[Exception] = None
            for i in range(max(1, retry)):
                try:
                    res = sdk.chat.completions.create(
                        messages=msgs, model=model_name, temperature=temp, top_p=top_p,
                        frequency_penalty=frequency_penalty, presence_penalty=presence_penalty,
                        max_tokens=max_tokens, extra_body=extra_body or None,
                        stream=self.stream, tools=tool_defs, tool_choice="auto")
                    if self.stream:
                        toolcalls, ans, _rc = self.collect_stream_toolcalls(res)
                    else:
                        res_msg = res.choices[0].message
                        toolcalls, ans = res_msg.tool_calls, res_msg.content
                    break
                except KeyboardInterrupt:
                    raise
                except Exception as ex:
                    last = ex
                    if i == retry - 1:
                        raise LLMError(f"tool-call completion failed after {retry} retries: {ex}") from ex
            msgs.append({"role": "assistant", "content": ans or "",
                         "tool_calls": [tc.model_dump() for tc in toolcalls]})
            if not toolcalls:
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
            for tc in toolcalls:
                if tc.function.name == tool_finish_name:
                    finished = True
                    break
                res_val, err = dispatch_tools(tool_dict, tc.function.name,
                                               json.loads(tc.function.arguments or "{}"))
                msgs.append({"role": "tool", "tool_call_id": tc.id,
                             "content": (err if err else json.dumps(res_val, ensure_ascii=False))[:50_000]})
            if finished:
                break
        ans = re.sub(r" thinking[\s\S]+? response", "", ans or "")
        return parse_output(ans) if parse_output else ans

    # ── streaming ──────────────────────────────────────────
    def collect_stream_content(self, resp: Iterable):
        content: List[str] = []
        rc: List[str] = []
        for chunk in resp:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                content.append(delta.content)
                self.check_model_repetition("".join(content))
            delta_rc = getattr(delta, "reasoning_content", "")
            if delta_rc:
                rc.append(delta_rc)
        return "".join(content), "".join(rc)

    def collect_stream_toolcalls(self, resp: Iterable):
        tool_calls: Dict[int, Any] = {}
        content: List[str] = []
        rc: List[str] = []
        for chunk in resp:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                content.append(delta.content)
            delta_rc = getattr(delta, "reasoning_content", "")
            if delta_rc:
                rc.append(delta_rc)
            for delta_tc in (delta.tool_calls or []):
                idx = delta_tc.index
                if idx not in tool_calls:
                    tc = copy.deepcopy(delta_tc)
                    tc.id, tc.function.name, tc.function.arguments = None, "", ""
                    tool_calls[idx] = tc
                tc = tool_calls[idx]
                if delta_tc.id:
                    tc.id = delta_tc.id
                if delta_tc.function.name:
                    tc.function.name += delta_tc.function.name
                if delta_tc.function.arguments:
                    tc.function.arguments += delta_tc.function.arguments
        return list(tool_calls.values()), "".join(content), "".join(rc)

    # ── text-to-image / image-to-image ─────────────────────
    def _save_img_data(self, img_data) -> bytes:
        if getattr(img_data, "b64_json", None):
            return base64.b64decode(img_data.b64_json)
        if getattr(img_data, "url", None):
            return urllib.request.urlopen(img_data.url, timeout=60).read()
        raise LLMError("image API returned no data")

    def call_tti(self, text: str, model_name: str, size: str = "1024x1024") -> bytes:
        """Text-to-image: return the PNG bytes from ``images.generate``."""
        sdk = self._build_client()
        data = sdk.images.generate(model=model_name, prompt=text, size=size,
                                   response_format="b64_json", n=1).data[0]
        return self._save_img_data(data)

    def call_tti_retry(self, text: str, model_name: str, size: str = "1024x1024",
                       retry=10, nothrow=True) -> Optional[bytes]:
        for i in range(max(1, retry)):
            try:
                return self.call_tti(text, model_name, size)
            except KeyboardInterrupt:
                raise
            except Exception as ex:
                if i == retry - 1 and not nothrow:
                    raise LLMError(f"text-to-image failed after {retry} retries: {ex}") from ex
        return None

    def call_iti(self, text: str, model_name: str, ref_imgs: List[bytes],
                 size: str = "1024x1024") -> bytes:
        """Image-to-image: re-render with one or more reference images (``images.edit``)."""
        if not ref_imgs:
            raise LLMError("image-to-image needs at least one reference image")
        sdk = self._build_client()
        data = sdk.images.edit(model=model_name, image=ref_imgs, prompt=text,
                               size=size, response_format="b64_json", n=1).data[0]
        return self._save_img_data(data)

    def call_iti_retry(self, text: str, model_name: str, ref_imgs: List[bytes],
                       size: str = "1024x1024", retry=10, nothrow=True) -> Optional[bytes]:
        for i in range(max(1, retry)):
            try:
                return self.call_iti(text, model_name, ref_imgs, size)
            except KeyboardInterrupt:
                raise
            except Exception as ex:
                if i == retry - 1 and not nothrow:
                    raise LLMError(f"image-to-image failed after {retry} retries: {ex}") from ex
        return None


# ── tool-parameter schema helpers (from the reference, pydantic-free) ──────

def base_schema(typ: str, desc: str, **extra) -> Dict[str, Any]:
    return {"type": typ, "description": desc, **extra}


def func_schema(name: str, desc: str, params: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "function",
            "function": {"name": name, "description": desc, "parameters": params}}


def params_schema(required: List[str] = (), **props) -> Dict[str, Any]:
    return {"type": "object", "required": list(required), "properties": props}


def model_schema(model, desc: str) -> Dict[str, Any]:
    """Object schema from a dict of fields (a pydantic model would use ``.model_json_schema()``)."""
    props = {k: base_schema("string", f"{k} field") for k in (model or {})}
    return {**params_schema(**props), "description": desc}


def str_list_schema(desc: str) -> Dict[str, Any]:
    return base_schema("array", desc, items={"type": "string"})


def str_str_map_schema(desc: str) -> Dict[str, Any]:
    return base_schema("object", desc, additionalProperties={"type": "string"})


class ToolsMixin:
    """Standard tool_* methods + OpenAI function definitions (stdlib subset).

    Provides workspace read/list/write helpers so the open tool loop
    (``call_llm_with_toolcall_retry`) can act on the current project.
    """

    _TOOL_PARAMS: Dict[str, Dict[str, Any]] = {
        "tool_print": params_schema(required=["text"], text=base_schema("string", "要打印的信息")),
        "tool_read_file": params_schema(required=["path"],
                                            path=base_schema("string", "项目内相对路径")),
        "tool_write_file": params_schema(required=["path", "content"],
                                         path=base_schema("string", "项目内相对路径"),
                                         content=base_schema("string", "要写入的文本内容")),
        "tool_list_files": params_schema(required=[],
                                         pattern=base_schema("string", "可选的文件名通配过滤")),
        "tool_finish": params_schema(),
    }

    def __init__(self) -> None:
        self.pj_dir = "."

    def tool_print(self, text: str):
        print(text)
        return True

    def tool_read_file(self, path: str):
        """Read a text file under the project dir (``pj_dir``)."""
        from pathlib import Path as _Path
        return (_Path(self.pj_dir) / path).read_text(encoding="utf-8")

    def tool_write_file(self, path: str, content: str):
        """Write a text file under the project dir (``pj_dir``)."""
        from pathlib import Path as _Path
        target = _Path(self.pj_dir) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"wrote {path}"

    def tool_list_files(self, pattern: str = ""):
        """List files under the project dir, optionally filtered by a glob."""
        import fnmatch
        import os as _os
        entries = _os.listdir(self.pj_dir)
        return sorted(fnmatch.filter(entries, pattern)) if pattern else sorted(entries)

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
