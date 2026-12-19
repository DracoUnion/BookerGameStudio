"""Agent — one method per OpenAIClient / SeedanceClient call.

Every place that calls a large model goes through this :class:`Agent`
(per the BookerAutoVideo/AGENTS.md agent conventions): each model call is one
method that builds its client from the global LLM/Seedance arguments, renders
its prompt from :mod:`BookerGameStudio.pmt`, calls the client, and parses the
answer with :func:`util.ext_cont_block`.

Subcommand handlers keep the surrounding concerns — resolving the game
package, reading image files, writing output files, and printing — and
delegate the actual model call to the Agent. The ``openai`` / ``requests``
clients are imported lazily, so non-model commands need no extra deps.
"""

from __future__ import annotations

import argparse
import os
from typing import List

from . import pmt
from .util import UsageError, ext_code_block, ext_cont_block, render


class Agent:
    """Encapsulates the model-call layer behind one method per call."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self._oa = None
        self._seed = None

    # ── clients (lazy) ──────────────────────────────────────
    def _openai_client(self):
        if self._oa is None:
            key = getattr(self.args, "key", None) or os.environ.get("OPENAI_API_KEY")
            if not key:
                raise UsageError("set -k/--key (or OPENAI_API_KEY) to call the model")
            from .openai import OpenAIClient
            self._oa = OpenAIClient.from_args(self.args)
        return self._oa

    def _image_client(self):
        """A non-streaming OpenAI client for image endpoints (TTI key/host win)."""
        from .openai import OpenAIClient
        key = getattr(self.args, "tti_key", None) or getattr(self.args, "key", None) \
            or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise UsageError("set -ik/--tti-key (or -k/--key / OPENAI_API_KEY) to generate")
        host = getattr(self.args, "tti_host", None) or getattr(self.args, "host", None)
        return OpenAIClient(api_key=key, base_url=host, stream=False)

    def _seedance_client(self):
        if self._seed is None:
            from .seedance import SeedanceAuthError, create_client_from_args
            try:
                self._seed = create_client_from_args(self.args)
            except SeedanceAuthError as error:
                raise UsageError(str(error))
        return self._seed

    # ── model resolution ─────────────────────────────────────
    def _text_model(self) -> str:
        model = getattr(self.args, "model", None)
        if not model:
            raise UsageError("set -m/--model for the model call")
        return model

    def _vision_model(self) -> str:
        model = getattr(self.args, "vmodel", None) or getattr(self.args, "model", None)
        if not model:
            raise UsageError("set -vm/--vmodel (or -m/--model) for the vision model")
        return model

    def _image_model(self) -> str:
        model = getattr(self.args, "tti_model", None) or getattr(self.args, "model", None)
        if not model:
            raise UsageError("set -im/--tti-model (or -m/--model) for the image model")
        return model

    # ── text / vision calls (OpenAIClient) ───────────────────
    def design_brief(self, request: str, reference_text: str) -> str:
        """Send the request + reference material to the model; return the unwrapped brief."""
        prompt = render(pmt.DESIGN_BRIEF_PMT, request=request, reference=reference_text)
        from .openai import LLMError
        try:
            return self._openai_client().ask_chatgpt_retry(
                prompt, self._text_model(), self.args, parse_output=ext_cont_block)
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    def critique(self, images: List[bytes], question: str | None = None) -> str:
        """Review game frames with the vision model (multi-image); unwrapped text."""
        prompt = question or pmt.ART_CRITIQUE_PMT
        from .openai import LLMError
        client = self._openai_client()
        try:
            if images:
                return client.call_vlm_multi_retry(list(images), prompt, self._vision_model(),
                                                  self.args, parse_output=ext_cont_block)
            return client.ask_chatgpt_retry(prompt, self._vision_model(), self.args,
                                            parse_output=ext_cont_block)
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    def judge(self, images: List[bytes], question: str | None = None) -> str:
        """Score frame consistency with the vision model; unwrapped text."""
        prompt = question or pmt.JUDGE_PMT
        from .openai import LLMError
        try:
            return self._openai_client().call_vlm_multi_retry(
                list(images), prompt, self._vision_model(), self.args,
                parse_output=ext_cont_block)
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    def review(self, spec: str, images: List[bytes] = (), question: str | None = None) -> str:
        """Independent review of the build material; unwrapped text.

        Text-only review uses the chat model; if stills are attached, the vision
        model reviews them (used by ``bgs session review --run`` / ``art-review``).
        """
        prompt = question or render(pmt.SESSION_REVIEW_PMT, spec=spec)
        from .openai import LLMError
        client = self._openai_client()
        try:
            if images:
                return client.call_vlm_multi_retry(list(images), prompt, self._vision_model(),
                                                  self.args, parse_output=ext_cont_block)
            return client.ask_chatgpt_retry(prompt, self._text_model(), self.args,
                                            parse_output=ext_cont_block)
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    def draft_bible(self, info: str) -> dict:
        """Draft an art-bible JSON object from the game info; retries on bad JSON."""
        import json as _json
        prompt = render(pmt.ART_BIBLE_DRAFT_PMT, info=info)

        def _parse(ans: str) -> dict:
            block = ext_code_block(ans) or ans
            return _json.loads(block)

        from .openai import LLMError
        try:
            return self._openai_client().call_llm_retry(
                prompt, self._text_model(), parse_output=_parse,
                retry=getattr(self.args, "retry", 10), temp=getattr(self.args, "temp", None),
                top_p=getattr(self.args, "top_p", None),
                frequency_penalty=getattr(self.args, "frequency_penalty", None),
                presence_penalty=getattr(self.args, "presence_penalty", None),
                max_tokens=getattr(self.args, "max_tokens", None),
                extra_body=getattr(self.args, "extra_body", None))
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    def chat(self, prompt: str, tools) -> str:
        """Open tool-calling loop; returns the final assistant text."""
        from .openai import LLMError
        try:
            return self._openai_client().call_llm_with_toolcall_retry(
                prompt, self._text_model(), tools.get_tool_defs(), tools.get_tool_dict(),
                tool_finish_name="tool_finish",
                retry=getattr(self.args, "retry", 10), temp=getattr(self.args, "temp", None),
                top_p=getattr(self.args, "top_p", None),
                frequency_penalty=getattr(self.args, "frequency_penalty", None),
                presence_penalty=getattr(self.args, "presence_penalty", None),
                max_tokens=getattr(self.args, "max_tokens", None),
                extra_body=getattr(self.args, "extra_body", None))
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    def ask_chatgpt_retry(self, prompt: str, model: str, args: argparse.Namespace) -> str:
        """Direct text completion via OpenAIClient, for agent.py usage."""
        from .openai import LLMError
        try:
            return self._openai_client().ask_chatgpt_retry(prompt, model, args)
        except LLMError as error:
            raise UsageError(f"model call failed: {error}")

    # ── image calls (OpenAIClient) ──────────────────────────
    def generate_image(self, prompt: str, size: str = "1024x1024") -> bytes:
        """Text-to-image via call_tti; returns PNG bytes."""
        from .openai import LLMError
        try:
            blob = self._image_client().call_tti_retry(prompt, self._image_model(), size, nothrow=False)
        except LLMError as error:
            raise UsageError(f"image generation failed: {error}")
        if blob is None:
            raise UsageError("image generation returned no data")
        return blob

    def derive_image(self, prompt: str, ref_images: List[bytes], size: str = "1024x1024") -> bytes:
        """Image-to-image via call_iti; returns PNG bytes."""
        from .openai import LLMError
        try:
            blob = self._image_client().call_iti_retry(prompt, self._image_model(), list(ref_images), size, nothrow=False)
        except LLMError as error:
            raise UsageError(f"image-to-image failed: {error}")
        if blob is None:
            raise UsageError("image-to-image returned no data")
        return blob

    # ── video call (SeedanceClient) ─────────────────────────
    def generate_video(self, prompt: str, *, first_frame=None, refs=None,
                        duration: int = 8, out_path) -> str:
        """Create → poll → download via SeedanceClient; returns the downloaded path."""
        from .seedance import SeedanceError
        client = self._seedance_client()
        try:
            task_id = client.create_video_task(prompt, duration=int(duration),
                                               first_frame=first_frame, ref_images=list(refs or []))
            video_url = client.wait_video_task(task_id)
            downloaded = client.download_video(video_url, str(out_path))
        except SeedanceError as error:
            raise UsageError(f"video generation failed: {error}")
        finally:
            client.close()
        return downloaded