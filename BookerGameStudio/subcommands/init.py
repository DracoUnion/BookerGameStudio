"""``bgs init`` — create a game from a template or adopt one into a project.

The pure-Python path scaffolds a playable ``plain``-engine starter (a frozen
game page, the ``ga.json`` manifest, design/requirements content and a
production flow record). The ``--adopt`` path in the original CLI binds an
authored template into an existing browser project and needs the Node harness;
here it is gated and reported as NOT_RUN.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import (
    ENGINES,
    GENRE_TEMPLATES,
    Package,
    gate_report,
    load_package,
    require_browser,
)
from ..util import (
    EXIT_FAIL,
    UsageError,
    is_game_id,
    now_iso,
    read_json_optional,
    safe_mkdir,
    suite_not_run,
    write_json,
    write_text,
)

_GAME_DIR = "game"
_STARTER_HTML = r"""<!doctype html>
<html lang="__LOCALE__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<title>__TITLE__</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0f1220; color: #e8ecff; font: 16px/1.4 system-ui, sans-serif; }
  #stage { position: relative; width: 100vw; height: 100vh; }
  canvas { display: block; width: 100%; height: 100%; touch-action: none; }
  .panel { position: absolute; inset: 0; display: grid; place-content: center; gap: 10px;
           background: rgba(10, 12, 24, .86); text-align: center; padding: 24px; }
  .panel h1 { font-size: 28px; margin: 0; }
  .panel p { max-width: 42ch; }
  button { font: inherit; padding: 10px 18px; border-radius: 10px; border: 0;
           background: #d97706; color: #111; cursor: pointer; }
  .hidden { display: none; }
</style>
</head>
<body>
<div id="stage">
  <canvas id="cv" width="960" height="600"></canvas>
  <div id="ready" class="panel">
    <h1>__TITLE__</h1>
    <p>__BRIEF__</p>
    <button id="start">Start</button>
  </div>
  <div id="result" class="panel hidden">
    <h1>__TITLE__</h1>
    <p id="score">Score: 0</p>
    <button id="again">Play again</button>
  </div>
</div>
<script>
// A compact playable starter. The rules encode the learning goal; replace the
// sample logic with the real topic while keeping start/pause/restart and the
// window.__GA__ readiness signal that the agent harness looks for.
(() => {
  const cv = document.getElementById('cv');
  const ctx = cv.getContext('2d');
  const ready = document.getElementById('ready');
  const result = document.getElementById('result');
  const scoreEl = document.getElementById('score');
  const keys = { left: false, right: false };
  let state = 'ready';           // ready | playing | paused | done
  let player = { x: 480, y: 520, w: 48, h: 48, vx: 0 };
  let items = [];
  let score = 0;
  const GOAL = 10;

  function reset() {
    player = { x: 480, y: 520, w: 48, h: 48, vx: 0 };
    items = [];
    score = 0;
    for (let i = 0; i < 6; i++) spawn(true);
    state = 'playing';
  }
  function spawn(start) {
    items.push({ x: 40 + Math.random() * (cv.width - 80),
                 y: start ? -20 : -20,
                 vy: 2 + Math.random() * 3, r: 18 });
  }
  function tick() {
    if (state !== 'playing') return;
    if (keys.left) player.vx = -8;
    else if (keys.right) player.vx = 8;
    else player.vx *= 0.9;
    player.x += player.vx;
    player.x = Math.max(0, Math.min(cv.width - player.w, player.x));
    for (const it of items) {
      it.y += it.vy;
      if (Math.abs((it.x - (player.x + player.w / 2))) < 30 &&
          Math.abs((it.y - (player.y + player.h / 2))) < 30) {
        it.dead = true; score += 1;
        if (score >= GOAL) { win(); return; }
      }
    }
    items = items.filter(it => !it.dead && it.y < cv.height + 40);
    if (!items.length) for (let i = 0; i < 4; i++) spawn(false);
    if (Math.random() < 0.02) spawn(false);
    // Losing path: fall off-screen too many times.
  }
  function win() {
    state = 'done';
    scoreEl.textContent = 'Score: ' + score;
    ready.classList.add('hidden');
    result.classList.remove('hidden');
  }
  function draw() {
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = '#38bdf8';
    for (const it of items) { ctx.beginPath(); ctx.arc(it.x, it.y, it.r, 0, 7); ctx.fill(); }
    ctx.fillStyle = state === 'playing' ? '#d97706' : '#f59e0b';
    ctx.fillRect(player.x, player.y, player.w, player.h);
    ctx.fillStyle = '#e8ecff'; ctx.font = '20px system-ui';
    ctx.fillText('Score ' + score + ' / ' + GOAL, 16, 30);
  }
  function frame() { if (state === 'playing') { tick(); draw(); } requestAnimationFrame(frame); }
  requestAnimationFrame(frame);

  document.getElementById('start').onclick = () => { ready.classList.add('hidden'); reset(); };
  document.getElementById('again').onclick = () => { result.classList.add('hidden'); reset(); };
  addEventListener('keydown', e => {
    if (e.key === 'ArrowLeft' || e.key === 'a') keys.left = true;
    if (e.key === 'ArrowRight' || e.key === 'd') keys.right = true;
    if ((e.key === ' ' || e.key === 'p') && state === 'playing') { state = 'paused'; }
    else if ((e.key === ' ' || e.key === 'p') && state === 'paused') { state = 'playing'; }
  });
  addEventListener('keyup', e => {
    if (e.key === 'ArrowLeft' || e.key === 'a') keys.left = false;
    if (e.key === 'ArrowRight' || e.key === 'd') keys.right = false;
  });
  cv.addEventListener('pointermove', e => {
    if (state !== 'playing') return;
    const rect = cv.getBoundingClientRect();
    player.x = (e.clientX - rect.left) / rect.width * cv.width - player.w / 2;
  });

  // Readiness signal the agent harness waits on before the first frame.
  window.__GA__ = {
    ready: true,
    reset, state: () => state, score: () => score,
    step: (action) => { // minimal discrete action interface
      if (action === 'left') keys.left = true; else if (action === 'right') keys.right = true;
      tick(); draw();
      setTimeout(() => { keys.left = keys.right = false; }, 0);
      return { score, terminated: state === 'done', paused: state === 'paused' };
    },
  };
})();
</script>
</body>
</html>
"""


def _brief_from_template(template: str) -> str:
    return f"Pick the {template.replace('-', ' ')} strategy. Apply the rule each move; the first two minutes should show the goal and the first action on their own."


def build_scaffold(
    destination: Path,
    *,
    game_id: str,
    title: str,
    title_zh: str | None = None,
    template: str | None = None,
    engine: str = "plain",
    pack: str | None = None,
    locale: str = "en",
    knowledge: str | None = None,
) -> Package:
    """Write a playable starter game into *destination* and load its manifest."""
    destination = destination.resolve()
    if (destination / "ga.json").is_file():
        raise UsageError(f"{destination} already has a ga.json; init an empty folder")

    if template and template not in GENRE_TEMPLATES:
        raise UsageError(f"unknown template {template}; available: {', '.join(GENRE_TEMPLATES)}")
    if engine not in ENGINES:
        raise UsageError(f"unknown engine {engine}; available: {', '.join(ENGINES)}")
    if not is_game_id(game_id):
        raise UsageError(f"game id must be a lowercase slug, got {game_id!r}")
    if template and engine not in ("plain", "realtime", "scene", "3d", "diorama"):
        raise UsageError(f"--template uses a built-in browser engine, not {engine!r}")

    brief = knowledge or _brief_from_template(template or "starter")
    html = _STARTER_HTML.replace("__TITLE__", title).replace("__LOCALE__", locale).replace("__BRIEF__", brief)

    safe_mkdir(destination / _GAME_DIR / "assets")
    safe_mkdir(destination / "design")
    safe_mkdir(destination / "production")
    write_text(destination / _GAME_DIR / "index.html", html)

    manifest = {
        "id": game_id,
        "title": title,
        **({"titleZh": title_zh} if title_zh else {}),
        "version": "0.1.0",
        "entry": f"{_GAME_DIR}/index.html",
        "domain": knowledge or "general",
        "playerCapability": "decide and apply the rule",
        "genre": template or "starter",
        "engine": engine,
        "minutes": 5,
        "i18n": {"default": locale, "locales": ["en", "zh-CN"]},
        "platforms": ["desktop", "phone"],
        "style": {"pack": pack or "cozy-pixel", "source": "project"},
        "art": {"line": "code"},
        "license": "CC0",
        "original": True,
        "env": {"capabilities": [{"id": "headless"}]},
        "thresholds": {"difficulty": 0.4},
        "claims": {"knowledge": True, "agents": True},
        "createdAt": now_iso(),
    }
    write_json(destination / "ga.json", manifest)

    write_json(destination / "requirements.json", {
        "version": 1,
        "requirements": [
            {"id": "R1", "text": f"The player can state and apply the {manifest['domain']} rule that decides the outcome.", "owner": "designer"},
            {"id": "R2", "text": "Start, pause and restart work by keyboard, mouse and touch.", "owner": "interface"},
            {"id": "R3", "text": "The rules in ga.json and the headless environment stay in sync.", "owner": "build"},
        ],
    })
    write_json(destination / "design" / "levels.json", {
        "structure": {"id": template or "starter", "tiers": 3},
        "onboarding": {"firstAction": "press Start"},
    })
    write_json(destination / "design" / "knowledge.json", {"goal": brief, "rules": []})
    write_json(destination / "production" / "flow.json", {"mode": "guided", "lang": locale, "current": "style"})
    write_json(destination / "qa" / "audio" / "ceremonies.json", {"ceremonies": []})
    return load_package(destination)


def init_hdl(args: argparse.Namespace) -> int:
    if getattr(args, "adopt", False):
        gate = require_browser()
        if not gate["ok"]:
            report = gate_report(gate, "init", detail="--adopt binds a template into a browser project via the Node harness")
            print(json.dumps(report, indent=2))
            return EXIT_FAIL
        # A Node/browser harness is available; still, adoption of authored content
        # is a Node-harness feature, so surface it clearly rather than faking it.
        print(gate_report(gate, "init", detail="--adopt needs the original Node harness to bind authored content"))
        return EXIT_FAIL

    if not args.dir:
        raise UsageError("bgs init <dir> --id <id> --title <title> [--template <name>] [--pack <look>]")
    if not args.id:
        raise UsageError("bgs init needs --id <lowercase-slug>")
    if not args.title:
        raise UsageError("bgs init needs --title <title>")

    pkg = build_scaffold(
        Path(args.dir),
        game_id=args.id,
        title=args.title,
        title_zh=args.title_zh,
        template=args.template,
        engine="realtime" if args.realtime else args.engine,
        pack=args.pack,
        knowledge=args.knowledge,
    )
    print(f"created {pkg.root / pkg.manifest['entry']}")
    print(f"manifest  {pkg.path('ga.json')}")
    print(f"preview   bgs serve {args.dir}")
    return 0


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "init", help="Create a game from a template, or adopt one into a project.",
        description=__doc__,
        epilog=f"Templates (--template): {', '.join(GENRE_TEMPLATES)}\n"
               f"Engines (--engine): {', '.join(ENGINES)} (plain is the browser starter)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("dir", nargs="?", help="destination folder for the new game")
    parser.add_argument("--id", help="lowercase game id / slug")
    parser.add_argument("--title", help="human title")
    parser.add_argument("--title-zh", help="Simplified Chinese title")
    parser.add_argument("--template", choices=GENRE_TEMPLATES, help="genre template")
    parser.add_argument("--engine", default="plain", choices=ENGINES, help="engine (default plain)")
    parser.add_argument("--pack", help="style pack id")
    parser.add_argument("--theme", help="legacy: theme name")
    parser.add_argument("--knowledge", help="the learning goal, in one sentence")
    parser.add_argument("--adopt", action="store_true", help="adopt a template into an existing project")
    parser.add_argument("--realtime", action="store_true", help="shortcut for --engine realtime")
    parser.set_defaults(func=init_hdl)
