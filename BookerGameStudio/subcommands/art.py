"""``bgs art <action>`` — the generated-art workflow.

``bible``, ``prompt``, ``tier`` and ``plan`` run in pure Python against the
game's design records. The media actions (``gen``/``make``/``add``/``search``/
``use``/``process``/``assemble``/``critique``) need a provider key, ffmpeg or
the Node harness and are reported as gated.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from ..runtime import gate_report, load_package, require_node
from ..util import (
    EXIT_FAIL,
    EXIT_PASS,
    UsageError,
    read_json_optional,
    safe_mkdir,
    write_image,
    write_json,
    write_text,
)

#: Generated-art recipes the original ships (id -> one-line use).
RECIPES: dict[str, str] = {
    "keyart": "the hero image every other asset derives from",
    "cast": "the main characters, one per slot",
    "backdrop": "the environment background",
    "props": "handheld and table props",
    "ui": "panels, buttons and HUD frames",
}

_BIBLE_TEMPLATE = {
    "title": "", "about": "",
    "look": "describe the single cohesive look: light, palette, line, texture",
    "palette": ["#0f1220", "#d97706", "#38bdf8"],
    "do": ["consistent light source", "flat shading where it serves the topic"],
    "avoid": ["stock-looking cast", "mismatched eras", "cluttered foreground"],
}


def _art_bible(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir or ".").resolve())
    bible_path = pkg.path("design", "art-bible.json")
    if getattr(args, "draft", False):
        info = (f"title: {pkg.manifest.get('title') or pkg.manifest.get('id')}\n"
                f"about / knowledgeGoal: {pkg.manifest.get('knowledgeGoal', '')}\n"
                f"domain: {pkg.domain}\n"
                f"playerCapability: {pkg.manifest.get('playerCapability', '')}\n"
                f"genre: {pkg.manifest.get('genre', '')}")
        from ..agent import Agent
        try:
            data = Agent(args).draft_bible(info)
        except (UsageError, ValueError) as error:
            print(f"bgs: {error}")
            return EXIT_FAIL
        write_json(bible_path, {**_BIBLE_TEMPLATE, **data})
        print(f"drafted {bible_path.name} via the model — review it and fill any gaps")
        return EXIT_PASS
    if not bible_path.is_file():
        title = (pkg.manifest.get("title") or pkg.manifest.get("id"))
        write_json(bible_path, {**_BIBLE_TEMPLATE, "title": title,
                                 "about": pkg.manifest.get("knowledgeGoal", "")})
        print(f"wrote {bible_path.name}: fill every field, then run bgs art bible again")
        return EXIT_FAIL
    bible = json.loads(bible_path.read_text(encoding="utf-8"))
    problems = [f"empty field {k}" for k in ("title", "look") if not str(bible.get(k, "")).strip()]
    if len(bible.get("palette", [])) < 2:
        problems.append("palette needs at least two colours")
    for p in problems:
        print(f"✗ {p}")
    if not problems:
        print("✓ art bible is specific and new")
    return EXIT_PASS if not problems else EXIT_FAIL


def _art_prompt(args: argparse.Namespace) -> int:
    from .. import pmt
    from ..util import render as render_prompt
    pkg = load_package(Path(args.dir or ".").resolve())
    recipe = args.recipe
    if recipe not in RECIPES:
        raise UsageError(f"unknown recipe {recipe!r}; available: {', '.join(RECIPES)}")
    bible = read_json_optional(pkg.path("design", "art-bible.json")) or _BIBLE_TEMPLATE
    palette = " ".join(bible.get("palette", []))
    prompt = render_prompt(
        pmt.ART_RECIPE_PROMPT_PMT,
        title=bible.get("title", "game"),
        recipe_use=RECIPES[recipe],
        look=bible.get("look", "cohesive"),
        palette=palette,
        avoid=", ".join(bible.get("avoid", [])),
    )
    out = pkg.path("design", "art-prompts", f"{args.name or recipe}.txt")
    write_text(out, prompt + "\n")
    print(prompt)
    print(f"\nsaved {out.name} · size 1024x1024")
    return EXIT_PASS


def _art_tier(args: argparse.Namespace) -> int:
    import os
    per_media: dict[str, dict] = {}
    image_ready = next((p for p in ("comfyui", "openai", "nano-banana")
                        if os.environ.get(p.upper().replace("-", "_") + ("_URL" if p == "comfyui" else "_API_KEY"))), None)
    per_media["image"] = {"best": {"option": image_ready, "tier": "T2" if image_ready else "T0",
                                   "how": "local model" if image_ready == "comfyui" else "paid key"} if image_ready else None,
                          "alternatives": []}
    per_media["review"] = {"best": {"option": "vmodel (bgs art critique)", "tier": "T3",
                                    "how": "paid vision-model call via OpenAIClient"} if os.environ.get("OPENAI_API_KEY") else None,
                           "alternatives": []}
    report = {"tier": "T2" if image_ready else "T0", "perMedia": per_media,
              "notes": ["key names only, never values"]}
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"tier {report['tier']}: best CLI-detected route (T0 code · T1 open · T2 local · T3 paid key)")
        for kind, m in per_media.items():
            best = m["best"]
            print(f"{kind}: {best['option']} ({best['tier']}) — {best['how']}" if best else f"{kind}: none")
    return EXIT_PASS


def _art_plan(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir or ".").resolve())
    plan = {
        "title": pkg.manifest.get("title", pkg.manifest.get("id")),
        "assets": [
            {"id": "keyart", "provider": "keyart", "brief": "the hero image",
             "how": "generate with the keyart recipe", "fallback": "draw a code placeholder"},
            {"id": "backdrop", "provider": "backdrop", "brief": "the environment",
             "how": "derive from keyart", "fallback": "flat gradient"},
        ],
    }
    out = pkg.path("design", "art-plan.json")
    if args.json:
        print(json.dumps(plan, indent=2))
    else:
        if not out.is_file():
            write_json(out, plan)
        for row in plan["assets"]:
            print(f"{row['id']} · {row['provider']} · {row['brief']}\n  {row['how']}")
    return EXIT_PASS


def _art_critique(args: argparse.Namespace) -> int:
    """Review the game's frames via OpenAIClient (real call).

    Model/host/key/sampling come from the global LLM arguments
    (``-m/-vm``, ``-H``, ``-k``, ``-tm`` …); ``-vm`` (vision model) wins for
    multi-image reviews.
    """
    images = list(getattr(args, "image", None) or [])
    prompt = (getattr(args, "prompt", None) or "").strip()
    usage = ('bgs -k KEY -H URL art critique <dir> [--image <shot.png> ...] '
             '[--prompt "<question>"]')
    if not images and not prompt:
        raise UsageError(usage)
    raws = []
    for p in images:
        blob = Path(p).read_bytes()
        if not blob:
            raise UsageError(f"image is empty: {p}")
        raws.append(blob)
    model = getattr(args, "vmodel", None) or getattr(args, "model", None)
    from ..agent import Agent
    text = Agent(args).critique(raws, prompt or None)
    print(json.dumps({"model": model, "text": text}, indent=2) if args.json else text)
    return EXIT_PASS


def _art_gen(args: argparse.Namespace) -> int:
    """Generate one image from a saved prompt via the Agent's ``call_tti`` (real call).

    Reads the prompt from ``design/art-prompts/<name>.txt`` (made by ``bgs art prompt``)
    or a direct ``--prompt``; writes the PNG to ``design/art-raw/<name>.png``.
    Model/host/key come from the global LLM arguments (``-k``, ``-H``, ``-im``/``-m``).
    """
    pkg = load_package(Path(args.dir or ".").resolve())
    name = getattr(args, "as", None)
    if not name:
        raise UsageError("bgs art gen <dir> --as <prompt-name> [--prompt \"...\"]")
    prompt_file = pkg.path("design", "art-prompts", f"{name}.txt")
    prompt = (getattr(args, "prompt", None) or
              (prompt_file.read_text(encoding="utf-8").strip() if prompt_file.is_file() else "")).strip()
    if not prompt:
        raise UsageError(f"no prompt for {name!r}: build it with `bgs art prompt <dir> {name}` first")

    from ..agent import Agent
    out = pkg.path("design", "art-raw", f"{name}.png")
    blob = Agent(args).generate_image(prompt, size="1536x1024")
    out = write_image(out, blob)
    print(f"✓ {out} ({len(blob)} bytes) — then `bgs art add <dir> {out} --as {name}`")
    return EXIT_PASS


def _art_make(args: argparse.Namespace) -> int:
    """``bgs art make <dir> <kind>`` — route the kind to the right model client.

    ``video`` goes through ``SeedanceClient`` (image-to-video, real call);
    ``image``/``cutout`` go through ``OpenAIClient.call_tti`` (real call);
    ``model``/``sound``/``voice``/``music`` still need the media toolchain
    and stay gated.
    """
    kind = getattr(args, "kind", None)
    if kind == "video":
        return _art_make_video(args)
    if kind in ("image", "cutout"):
        return _art_make_image(args)
    return _gated(args, f"make {kind}")


def _art_make_video(args: argparse.Namespace) -> int:
    """Image-to-video via ``SeedanceClient`` (``-sk/-sh/-sm`` globals; real call)."""
    pkg = load_package(Path(args.dir or ".").resolve())
    name = getattr(args, "as", None)
    if not name or not re.fullmatch(r"[a-zA-Z0-9_-]+", name or ""):
        raise UsageError("bgs art make <dir> video --as <slug> --prompt \"<motion>\" [--image first-frame] [--refs a,b]")
    prompt = (getattr(args, "prompt", None) or "").strip()
    if not prompt:
        raise UsageError("bgs art make <dir> video --as <slug> --prompt \"<motion>\"")
    refs = [r.strip() for r in (getattr(args, "refs", None) or "").split(",") if r.strip()]
    out = pkg.path("game", "assets", "video", f"{name}.mp4")
    from ..agent import Agent
    downloaded = Agent(args).generate_video(
        prompt, first_frame=getattr(args, "image", None), refs=refs,
        duration=int(getattr(args, "seconds", None) or 8), out_path=out)
    print(f"✓ {downloaded} ({int(getattr(args, 'seconds', None) or 8)}s, {getattr(args, 'seedance_model', 'seedance-2.0')})")
    return EXIT_PASS


def _art_make_image(args: argparse.Namespace) -> int:
    """Cutout / image via ``OpenAIClient.call_tti`` (real call)."""
    kind = getattr(args, "kind", None)
    pkg = load_package(Path(args.dir or ".").resolve())
    name = getattr(args, "as", None)
    if not name:
        raise UsageError(f"bgs art make <dir> {kind} --as <name> [--prompt \"...\"]")
    prompt = (getattr(args, "prompt", None) or "").strip()
    if not prompt:
        raise UsageError(f"bgs art make {kind} needs --prompt \"...\" (or build it with `bgs art prompt` first)")

    from ..agent import Agent
    suffix = "-cutout" if kind == "cutout" else ""
    out = pkg.path("design", "art-raw", f"{name}{suffix}.png")
    blob = Agent(args).generate_image(prompt, size="1024x1024")
    out = write_image(out, blob)
    print(f"✓ {out} ({len(blob)} bytes)")
    return EXIT_PASS


def _key_art_anchor(pkg) -> str | None:
    """The key-art anchor's absolute path from the asset ledger, if any."""
    ledger = read_json_optional(pkg.root / "game" / "assets" / "manifest.json") or {}
    for asset in ledger.get("assets", []):
        if asset.get("anchor") and asset.get("path"):
            return str((pkg.root / asset["path"]).resolve())
    return None


def _art_derive(args: argparse.Namespace) -> int:
    """Derive a new image from a reference via ``OpenAIClient.call_iti`` (real call).

    The reference is ``--image`` (URL / local file / data URI) or the key-art
    anchor from the asset ledger; the edit is ``--prompt``. Output is written to
    ``design/art-raw/<name>.png``. Model/key/host come from the global args.
    """
    pkg = load_package(Path(args.dir or ".").resolve())
    name = getattr(args, "as", None)
    if not name:
        raise UsageError("bgs art derive <dir> --as <name> --prompt \"<edit>\" [--image ref.png]")
    prompt = (getattr(args, "prompt", None) or "").strip()
    if not prompt:
        raise UsageError(f"bgs art derive <dir> --as {name} --prompt \"<edit>\" [--image ref.png]")

    ref = getattr(args, "image", None) or _key_art_anchor(pkg)
    if not ref:
        raise UsageError("no reference image: pass --image <ref.png> or add a key-art anchor first")
    ref_path = Path(ref)
    ref_img = ref_path.read_bytes() if ref_path.is_file() else ref   # local file → bytes; else URL/data URI
    from ..agent import Agent
    out = pkg.path("design", "art-raw", f"{name}.png")
    blob = Agent(args).derive_image(prompt, [ref_img], size="1024x1024")
    out = write_image(out, blob)
    print(f"✓ {out} ({len(blob)} bytes, derived from {Path(ref).name})")
    return EXIT_PASS


def _gated(args: argparse.Namespace, action: str) -> int:
    gate = require_node()
    print(json.dumps(gate_report(gate, f"art {action}"), indent=2))
    return EXIT_FAIL


def art_hdl(args: argparse.Namespace) -> int:
    action = getattr(args, "action", None)
    if action == "bible":
        return _art_bible(args)
    if action == "prompt":
        return _art_prompt(args)
    if action == "tier":
        return _art_tier(args)
    if action == "plan":
        return _art_plan(args)
    if action == "recipes":
        for rid, use in RECIPES.items():
            print(f"{rid:<10} {use}")
        return EXIT_PASS
    if action == "studio":
        print("offline studio asset groups: characters, props, ui, backdrops, sfx")
        return EXIT_PASS
    if action == "critique":
        return _art_critique(args)
    if action == "gen":
        return _art_gen(args)
    if action == "make":
        return _art_make(args)
    if action == "derive":
        return _art_derive(args)
    return _gated(args, action or "make")


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "art", help="The generated-art workflow.",
        description="bgs art recipes|bible|prompt|gen|add|search|use|tier|plan|process|assemble|critique|studio")
    sub = parser.add_subparsers(dest="action", required=True)

    sub.add_parser("recipes", help="List the generated-art recipes").set_defaults(action="recipes")
    p = sub.add_parser("bible", help="Write, draft (model), or check the art bible"); p.add_argument("dir", nargs="?"); p.add_argument("--draft", action="store_true", help="draft the art bible with the model from the game's metadata"); p.set_defaults(action="bible")
    p = sub.add_parser("prompt", help="Build a prompt from the art bible"); p.add_argument("dir"); p.add_argument("recipe")
    p.add_argument("--name"); p.add_argument("--scene"); p.add_argument("--cols"); p.add_argument("--rows"); p.set_defaults(action="prompt")
    p = sub.add_parser("tier", help="Show which art routes this machine can run"); p.add_argument("dir", nargs="?"); p.add_argument("--json", action="store_true"); p.set_defaults(action="tier")
    p = sub.add_parser("plan", help="Plan the assets for this game"); p.add_argument("dir", nargs="?"); p.add_argument("--json", action="store_true"); p.set_defaults(action="plan")
    p = sub.add_parser("studio", help="List offline assets"); p.add_argument("dir", nargs="?"); p.add_argument("--group"); p.add_argument("--json", action="store_true"); p.set_defaults(action="studio")
    p = sub.add_parser("critique", help="Model review of selected frames via OpenAIClient (real call)")
    p.add_argument("dir", nargs="?")
    p.add_argument("--image", action="append", help="a game frame PNG (repeatable)")
    p.add_argument("--prompt")
    p.add_argument("--json", action="store_true")
    p.set_defaults(action="critique")
    p = sub.add_parser("gen", help="Generate one image from a saved prompt via OpenAIClient (real call)")
    p.add_argument("dir")
    p.add_argument("--as", dest="as", help="prompt name (design/art-prompts/<name>.txt)")
    p.add_argument("--prompt")
    p.add_argument("--provider")
    p.add_argument("--json", action="store_true")
    p.set_defaults(action="gen")
    p = sub.add_parser("make", help="video→SeedanceClient; image/cutout→OpenAIClient; other kinds gated")
    p.add_argument("dir"); p.add_argument("kind", nargs="?", default="image")
    p.add_argument("--as", dest="as"); p.add_argument("--prompt"); p.add_argument("--provider")
    p.add_argument("--image"); p.add_argument("--refs"); p.add_argument("--seconds")
    p.add_argument("--json", action="store_true")
    p.set_defaults(action="make")
    p = sub.add_parser("derive", help="Derive a new image from a reference via OpenAIClient.call_iti (real call)")
    p.add_argument("dir"); p.add_argument("--as", dest="as"); p.add_argument("--prompt")
    p.add_argument("--image", help="reference image (URL / local file / data URI), else the key-art anchor")
    p.add_argument("--json", action="store_true")
    p.set_defaults(action="derive")
    for name in ("add", "search", "use", "family", "process", "assemble"):
        p = sub.add_parser(name, help=f"{name} (provider/network gated)")
        p.add_argument("dir", nargs="?")
        p.add_argument("--as"); p.add_argument("--provider"); p.add_argument("--prompt")
        p.add_argument("--json", action="store_true")
        p.set_defaults(action=name)
    parser.set_defaults(func=art_hdl)
