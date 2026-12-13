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
from BookerGameStudio.__main__ import main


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


def test_openai_call_llm_retry(monkeypatch) -> None:
    client = bgs_openai.OpenAIClient(api_key="k", base_url="https://api.test/v1")
    calls: list[str] = []

    def fake_post(url, payload, *, headers, timeout):
        calls.append(url)
        return 200, json.dumps({"choices": [{"message": {"content": "hello"}}]}).encode()

    monkeypatch.setattr(bgs_openai, "_post_json", fake_post)
    assert client.call_llm_retry("hi", "gpt-4", retry=2) == "hello"
    assert calls and calls[0] == "https://api.test/v1/chat/completions"


def test_openai_tool_loop(monkeypatch) -> None:
    from argparse import Namespace

    client = bgs_openai.OpenAIClient(api_key="k", base_url="https://api.test/v1")
    seq = iter([
        {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "1", "function": {"name": "tool_finish", "arguments": "{}"}}]}}]},
    ])
    def fake_post(url, payload, *, headers, timeout):
        return 200, json.dumps(next(seq)).encode()
    monkeypatch.setattr(bgs_openai, "_post_json", fake_post)
    tools = bgs_openai.ToolsMixin()
    args = Namespace(retry=3)
    out = client.call_llm_with_toolcall_retry(
        "go", "gpt-4", tools.get_tool_defs(), tools.get_tool_dict(),
        tool_finish_name="tool_finish", retry=3)
    assert isinstance(out, str)


def test_art_critique_cli_no_key(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    frame = _valid_png(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    code, out = run(["art", "critique", str(pkg_dir), "--image", str(frame), "--yes"])
    assert code == 2  # missing key is a setup error (reported on stderr)


def test_art_critique_cli_refuses_without_yes(tmp_path) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    code, out = run(["-k", "KEY", "-m", "m", "art", "critique", str(pkg_dir),
                     "--prompt", "is it readable"])
    assert code == 2  # a paid model call requires --yes


def test_art_critique_ok(tmp_path, monkeypatch) -> None:
    pkg_dir = tmp_path / "g"
    run(["init", str(pkg_dir), "--id", "g", "--title", "G"])
    frame = _valid_png(tmp_path)

    def fake_post(url, payload, *, headers, timeout):
        content = payload["messages"][0]["content"]
        assert any(c.get("type") == "image_url" for c in content)
        return 200, json.dumps(
            {"choices": [{"message": {"content": "tighten the lighting"}}]}).encode()

    monkeypatch.setattr(bgs_openai, "_post_json", fake_post)
    code, out = run(["-k", "KEY", "-vm", "vis-model", "art", "critique", str(pkg_dir),
                     "--image", str(frame), "--yes"])
    assert code == 0 and "tighten the lighting" in out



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
    code, out = run(["help"])
    assert code == 0
    assert "verify" in out and "serve" in out and "doctor" in out
    code, out = run(["help", "--all"])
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
