"""End-to-end tests for the bgs CLI, driven in-process."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import struct
import tempfile
import urllib.request
from pathlib import Path

import pytest

from BookerGameStudio import openai as bgs_openai
from BookerGameStudio import seedance as bgs_seedance
from BookerGameStudio.__main__ import main


class _Fn:
    def __init__(self, name, args):
        self.name, self.arguments = name, args


class _TC:
    def __init__(self, tc_id, name, args="{}"):
        self.id, self.function, self.type = tc_id, _Fn(name, args), "function"

    def model_dump(self):
        return {"id": self.id, "type": "function",
                "function": {"name": self.function.name, "arguments": self.function.arguments}}


class _Msg:
    def __init__(self, content, tcs):
        self.content, self.tool_calls, self.reasoning_content = content, tcs, ""


def _resp(content, tcs):
    return type("R", (), {"choices": [type("C", (), {"message": _Msg(content, tcs)})()]})()


def _img_resp(b64):
    return type("R", (), {"data": [type("D", (), {"b64_json": b64, "url": None})()]})()


def _patch_sdk(monkeypatch, *, content="hello", tool_calls=None,
               image_b64=b""):
    """Patch build_openai_client to return a fake openai.OpenAI with the given responses.

    ``image_b64`` defaults to the valid base64 of b"PNGDATA" (the SDK path
    base64-decodes ``b64_json``)."""
    image_b64 = base64.b64encode(b"PNGDATA") if not image_b64 else image_b64
    tcs = [_TC("1", n, a) for (n, a) in (tool_calls or [])]

    class _Completions:
        def create(self, **kw):
            return _resp(content, tcs)

    class _Images:
        def generate(self, **kw):
            return _img_resp(image_b64)

        def edit(self, **kw):
            return self.generate(**kw)

    class _Chat:
        completions = _Completions()

    fake = type("FakeOpenAI", (), {"chat": _Chat(), "images": _Images()})()
    monkeypatch.setattr(bgs_openai, "build_openai_client", lambda *a, **k: fake)
    return fake


def _valid_png(tmp_path: Path, name: str = "frame.png") -> Path:
    """Craft a minimal, validator-acceptable 16x16 PNG."""
    sig = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    png = bytearray(57)
    png[0:16] = sig
    png[16:20] = struct.pack(">I", 16)
    png[20:24] = struct.pack(">I", 16)
    png[45:57] = b"\x00\x00\x00\x00IEND\xaeB`\x82"
    path = tmp_path / name
    path.write_bytes(bytes(png))
    return path


def test_seedance_from_args_no_key(tmp_path, monkeypatch) -> None:
    from argparse import Namespace
    monkeypatch.delenv("SEEDANCE_API_KEY", raising=False)
    from BookerGameStudio.seedance import SeedanceAuthError
    with pytest.raises(SeedanceAuthError):
        bgs_seedance.create_client_from_args(Namespace(seedance_key=None, seedance_host=None,
                                                       seedance_model=None, poll_timeout=600))


def test_seedance_model_alias() -> None:
    assert bgs_seedance._resolve_model("seedance-2.0", "seedance-2.0") == "doubao-seedance-2-0-260128"
    assert bgs_seedance._resolve_model("doubao-seedance-2-0-260128", "x") == "doubao-seedance-2-0-260128"


def test_seedance_video_flow(tmp_path) -> None:
    class _Resp:
        def __init__(self, status=200, json_data=None, text=""):
            self.status_code, self._json, self.text = status, json_data or {}, text

        def json(self):
            return self._json

    class _Session:
        def post(self, url, json=None, timeout=None):
            if url.endswith("/contents/generations/tasks"):
                return _Resp(200, {"id": "t1"})
            return _Resp(200, {"data": [{"url": "http://x/img.png"}]})

        def get(self, url, timeout=None, **kw):
            if "/contents/generations/tasks/" in url:
                return _Resp(200, {"status": "succeeded", "content": {"video_url": "http://x/v.mp4"}})
            return _Resp(404, {}, "nf")

    client = bgs_seedance.SeedanceClient(api_key="k", model="seedance-2.0")
    client._http = _Session()
    task_id = client.create_video_task("a ball bounces", duration=8, first_frame=None)
    assert task_id == "t1"
    assert client.wait_video_task(task_id) == "http://x/v.mp4"


def test_art_make_video_cli_no_key(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    monkeypatch.delenv("SEEDANCE_API_KEY", raising=False)
    code, out = run(["art", "make", str(pkg_dir), "video", "--as", "clip",
                     "--prompt", "a ball bounces"])
    assert code == 2  # missing Seedance key is a setup error (reported on stderr)


def test_openai_call_llm_retry(monkeypatch) -> None:
    _patch_sdk(monkeypatch, content="hello")
    client = bgs_openai.OpenAIClient(api_key="k", base_url="https://api.test/v1", stream=False)
    assert client.call_llm_retry("hi", "gpt-4", retry=2) == "hello"


def test_openai_tool_loop(monkeypatch) -> None:
    from argparse import Namespace

    _patch_sdk(monkeypatch, content="", tool_calls=[("tool_finish", "{}")])
    client = bgs_openai.OpenAIClient(api_key="k", base_url="https://api.test/v1", stream=False)
    tools = bgs_openai.ToolsMixin()
    out = client.call_llm_with_toolcall_retry(
        "go", "gpt-4", tools.get_tool_defs(), tools.get_tool_dict(),
        tool_finish_name="tool_finish", retry=3)
    assert isinstance(out, str)


def test_openai_call_tti(monkeypatch) -> None:
    _patch_sdk(monkeypatch)
    client = bgs_openai.OpenAIClient(api_key="k", base_url="https://api.test/v1", stream=False)
    assert client.call_tti("a blue cube", "gpt-image-1", "1024x1024") == b"PNGDATA"


def test_art_critique_cli_no_key(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    frame = _valid_png(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    code, out = run(["art", "critique", str(pkg_dir), "--image", str(frame)])
    assert code == 2  # missing key is a setup error (reported on stderr)


def test_art_critique_requires_prompt_or_image(tmp_path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    code, out = run(["-ok", "KEY", "-om", "m", "art", "critique", str(pkg_dir)])
    assert code == 2  # a review needs at least one frame or a question


def test_art_critique_ok(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    frame = _valid_png(tmp_path)
    _patch_sdk(monkeypatch, content="tighten the lighting")
    code, out = run(["-ST", "-ok", "KEY", "-ov", "vis-model", "art", "critique", str(pkg_dir),
                     "--image", str(frame)])
    assert code == 0 and "tighten the lighting" in out


def test_assets_gen_ok(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    _patch_sdk(monkeypatch)
    code, out = run(["-ik", "KEY", "-im", "gpt-image-1", "assets", "gen", str(pkg_dir),
                     "--prompt", "a blue cube"])
    assert code == 0 and "gpt-image-1" in out
    assert (pkg_dir / "design" / "art-raw" / "generated.png").is_file()


def test_art_gen_ok(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    (pkg_dir / "design" / "art-prompts").mkdir(parents=True)
    (pkg_dir / "design" / "art-prompts" / "keyart.txt").write_text("hero shot\n")
    _patch_sdk(monkeypatch)
    code, out = run(["-ok", "KEY", "-om", "gpt-image-1", "art", "gen", str(pkg_dir),
                     "--as", "keyart"])
    assert code == 0 and "keyart.png" in out
    assert (pkg_dir / "design" / "art-raw" / "keyart.png").is_file()


def test_openai_call_iti(monkeypatch) -> None:
    _patch_sdk(monkeypatch)
    client = bgs_openai.OpenAIClient(api_key="k", base_url="https://api.test/v1", stream=False)
    assert client.call_iti("restyle", "gpt-image-1", [b"REF"]) == b"PNGDATA"


def test_art_derive_ok(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    ref = _valid_png(tmp_path, "ref.png")
    _patch_sdk(monkeypatch)
    code, out = run(["-ok", "KEY", "-om", "gpt-image-1", "art", "derive", str(pkg_dir),
                     "--as", "backdrop", "--prompt", "wider sky", "--image", str(ref)])
    assert code == 0 and "backdrop.png" in out
    assert (pkg_dir / "design" / "art-raw" / "backdrop.png").is_file()


def test_judge_ok(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    still = _valid_png(tmp_path, "a.png")
    _patch_sdk(monkeypatch, content="score 8; tighten lighting")
    code, out = run(["-ST", "-ok", "KEY", "-ov", "vis", "judge", str(pkg_dir),
                     "--image", str(still)])
    assert code == 0 and "score 8" in out
    assert (pkg_dir / "qa" / "visual-judge.txt").is_file()


def test_chat_tool_loop_cli(tmp_path, monkeypatch) -> None:
    _patch_sdk(monkeypatch, content="done")
    code, out = run(["-ST", "-ok", "KEY", "-om", "gpt-4", "chat", "summarize the project"])
    assert code == 0 and "done" in out



def run(args: list[str], cwd: Path | None = None) -> tuple[int, str]:
    """Run the CLI and capture (exit_code, stdout)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(args)
    return code, out.getvalue()


def test_where_and_version(tmp_path: Path) -> None:
    code, out = run(["where"])
    assert code == 0 and out.strip()
    code, out = run(["version"])
    assert code == 0 and out.startswith("bgs ")


def test_help_lists_commands() -> None:
    code, out = run(["help_cmd"])
    assert code == 0
    assert "verify" in out and "serve" in out and "doctor" in out
    code, out = run(["help_cmd", "--all"])
    assert "art" in out and "assets" in out


def test_init_scaffolds_a_playable_game(tmp_path: Path) -> None:
    dest = tmp_path / "sorter"
    code, out = run(["init", str(dest), "--id", "sorter",
                     "--title", "Big-O Warehouse", "--template", "logic-puzzle",
                     "--knowledge", "pick the sort that fits each truck"])
    assert code == 0, out
    assert (dest / "ga.json").is_file()
    assert (dest / "game" / "index.html").is_file()
    assert (dest / "requirements.json").is_file()
    manifest = json.loads((dest / "ga.json").read_text())
    assert manifest["id"] == "sorter" and manifest["entry"] == "game/index.html"
    assert "window.__GA__" in (dest / "game" / "index.html").read_text()


def test_init_rejects_bad_slug(tmp_path: Path) -> None:
    dest = tmp_path / "x"
    code, _ = run(["init", str(dest), "--id", "Bad ID", "--title", "T"])
    assert code == 2  # usage error


def test_serve_returns_a_real_url(tmp_path: Path) -> None:
    from BookerGameStudio.runtime import serve, load_package

    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    pkg = load_package(pkg_dir)
    server = serve(pkg.root)
    try:
        url = server.base + pkg.manifest["entry"]
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read().decode()
            assert resp.status == 200
            assert "window.__GA__" in body
    finally:
        server.close()


def test_verify_runs_pure_suites_and_gates_browser(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    code, out = run(["verify", str(pkg_dir)])
    report = json.loads((pkg_dir / "qa" / "verification.json").read_text())
    assert report["suites"]["spec"]["status"] == "PASS"
    assert report["suites"]["build"]["status"] == "PASS"
    assert "launch" in report["suites"]
    assert report["suites"]["launch"]["status"] in ("NOT_RUN", "PASS")
    # Overall is NOT_RUN while browser suites are pending.
    assert code in (0, 1)


def test_build_id_and_spec_check(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    code, out = run(["build-id", str(pkg_dir)])
    assert code == 0 and "digest" in out
    code, out = run(["spec-check", str(pkg_dir), "--lint"])
    assert code == 0 and "well formed" in out


def test_registry_check_and_publish(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    reg = tmp_path / "registry.json"
    code, out = run(["registry", "check", str(tmp_path)])
    assert reg.is_file()  # created empty on first check

    code, out = run(["publish", str(pkg_dir), "--registry", str(reg), "--json"])
    data = json.loads(reg.read_text())
    assert any(g["id"] == "g" for g in data["games"])
    assert code in (0, 1)  # publish re-validates the registry


def test_doctor_reports_hosts() -> None:
    code, out = run(["doctor"])
    assert code in (0, 1)
    assert "Hosts:" in out and "Claude Code" in out


def test_assets_check_and_art_bible(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    code, out = run(["assets", "check", str(pkg_dir)])
    assert code == 0 and "ok" in out.lower()
    code, out = run(["art", "bible", str(pkg_dir)])
    assert code == 1  # the fresh bible is incomplete → fail until filled
    assert (pkg_dir / "design" / "art-bible.json").is_file()


def test_session_preprompts_and_agents_are_gated(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    code, out = run(["session", "review", str(pkg_dir), "--host", "manual"])
    assert code == 0 and "prompt:" in out

    code, out = run(["env", str(pkg_dir)])
    assert code == 1 and "gate" in out or "node" in out.lower()


def test_playtest_summary(tmp_path: Path) -> None:
    s = tmp_path / "session.json"
    s.write_text(json.dumps({"events": [{"kind": "action", "action": "left"},
                                         {"kind": "terminate"}]}))
    code, out = run(["playtest-summary", str(s)])
    data = json.loads(out)
    assert data["events"] == 2 and data["ended"] is True


def test_pmt_render_and_cont_block() -> None:
    from BookerGameStudio import pmt
    from BookerGameStudio.util import render, ext_cont_block
    out = render(pmt.DESIGN_BRIEF_PMT, request="r", reference="x")
    assert "{request}" not in out and "r" in out and "x" in out
    assert ext_cont_block("[content] hello\nworld [/content]") == "hello\nworld"
    assert ext_cont_block("no markers here") == "no markers here"


def test_agent_design_brief(monkeypatch) -> None:
    from argparse import Namespace
    from BookerGameStudio.agent import Agent
    _patch_sdk(monkeypatch, content="design brief body")
    args = Namespace(oai_model="gpt-4o", oai_key="KEY", oai_host=None, no_stream=True, retry=3,
                     temp=1, top_p=None, frequency_penalty=None, presence_penalty=None,
                     max_tokens=None, extra_body=None, read_timeout=120, conn_timeout=60,
                     repetition_regex="", no_think=False)
    text = Agent(args).design_brief("a sorting game", "reference text")
    assert text == "design brief body"


def test_start_with_reference(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    ref = tmp_path / "ref.txt"
    ref.write_text("seafood spoilage bacteria")
    _patch_sdk(monkeypatch, content="design brief body")
    code, out = run(["-ST", "-ok", "KEY", "-om", "gpt-4o", "start", str(pkg_dir),
                     "食品保鲜游戏", "-rf", str(ref)])
    assert code == 0
    assert (pkg_dir / "design" / "llm-design.md").is_file()
    assert "design brief body" in (pkg_dir / "design" / "llm-design.md").read_text(encoding="utf-8")


def test_session_review_run(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    _patch_sdk(monkeypatch, content="design brief body\n[content] review passes [/content]")
    code, out = run(["-ST", "-ok", "KEY", "-om", "gpt-4o", "session", "review", str(pkg_dir), "--run"])
    assert code == 0
    assert "review passes" in (pkg_dir / "qa" / "sessions" / "review" / "review.md").read_text(encoding="utf-8")


def test_art_bible_draft(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    _patch_sdk(monkeypatch, content='{"title":"Croissant","about":"bakery","look":"warm","palette":["#fff","#000"],"do":["x"],"avoid":["y"]}')
    code, out = run(["-ST", "-ok", "KEY", "-om", "gpt-4o", "art", "bible", str(pkg_dir), "--draft"])
    assert code == 0
    assert '"Croissant"' in (pkg_dir / "design" / "art-bible.json").read_text(encoding="utf-8")


def test_write_image_uses_real_extension(tmp_path) -> None:
    from BookerGameStudio.util import write_image
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 32  # JPEG SOI magic
    out = write_image(tmp_path / "art-raw" / "shot.png", jpeg)
    assert out.endswith(".jpg"), out
    assert (tmp_path / "art-raw" / "shot.jpg").read_bytes() == jpeg
    # unknown magic keeps the requested extension
    out2 = write_image(tmp_path / "art-raw" / "k.png", b"PNGDATA")
    assert out2.endswith(".png"), out2


def test_flow_stage_detection(tmp_path) -> None:
    from BookerGameStudio.subcommands import flow as flow_mod
    d = tmp_path / "proj"
    d.mkdir()
    flow_mod._ensure_dirs(d)
    (d / "ga.json").write_text('{"id":"proj","entry":"game/index.html"}', encoding="utf-8")
    # No kickoff yet → ask
    assert flow_mod._stage_status(d) == "ask"
    # kickoff without answer → still ask
    (d / "design" / "kickoff.json").write_text('{"answer": ""}', encoding="utf-8")
    assert flow_mod._stage_status(d) == "ask"
    # kickoff answered but no concept-scores → concept
    (d / "design" / "kickoff.json").write_text('{"answer": "learn fractions"}', encoding="utf-8")
    assert flow_mod._stage_status(d) == "concept"
    # concept-scores present but no pick → pick
    (d / "design" / "concept-scores.json").write_text("{}", encoding="utf-8")
    assert flow_mod._stage_status(d) == "pick"
    # concept-pick present, art-bible missing → art
    (d / "design" / "concept-pick.json").write_text("{}", encoding="utf-8")
    assert flow_mod._stage_status(d) == "art"
    # art-bible present but default index.html → template
    (d / "design" / "art-bible.json").write_text("{}", encoding="utf-8")
    (d / "game" / "index.html").write_text("Fox Bakery", encoding="utf-8")
    assert flow_mod._stage_status(d) == "template"
    # index.html replaced → slice
    (d / "game" / "index.html").write_text("<h1>Fractions</h1>", encoding="utf-8")
    assert flow_mod._stage_status(d) == "slice"


def test_flow_next_run_executes_stage(tmp_path, monkeypatch) -> None:
    import BookerGameStudio.agent as agent_mod

    # Start a project with the kickoff already answered → current stage is concept.
    d = tmp_path / "g"
    with contextlib.redirect_stdout(io.StringIO()):
        run(["start", str(d), "measure and compare fractions with play"])
    (d / "design" / "kickoff.json").write_text(
        '{"answer": "learn fractions by halving shapes"}', encoding="utf-8")

    calls = {}

    class FakeAgent:
        def __init__(self, args):
            pass

        def chat(self, prompt, tools):
            calls["prompt"] = prompt
            calls["tools"] = sorted(tools.get_tool_dict())
            return "concepts written"

    monkeypatch.setattr(agent_mod, "Agent", FakeAgent)
    code, outstr = run(["next", str(d), "--run"])
    assert code == 0
    assert "call_llm_with_toolcall_retry" in outstr
    # the tool loop got all four base tools + the new write tool
    assert set(calls["tools"]) == {"tool_print", "tool_read_file", "tool_write_file",
                                  "tool_list_files", "tool_finish"}
    assert "concept" in calls["prompt"]


