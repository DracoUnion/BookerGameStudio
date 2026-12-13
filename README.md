# BookerGameStudio · bgs (Python)

A Python re-implementation of the **Game-Anything `ga` gate CLI** from
[HKUDS/Game-Anything](https://github.com/HKUDS/Game-Anything). "Turn any
knowledge into a game. Players and AI agents share the same rules, seeds and
rewards."

The original `ga` is a Node.js harness (`harness/cli/ga.mjs`) with a large
command surface. This project keeps that **command surface** but rewrites it
in Python and organises the code after the
**BookerMarkdownTool module architecture** (see
[`doc/项目结构.md`](doc/项目结构.md)):

- a single entry point that registers each subcommand module and dispatches;
- shared generic helpers (`util`) and a domain client layer (`runtime`);
- subcommand modules in two patterns: **orchestrator + agent** (e.g. `verify`)
  and **open prepare/finish loop** (e.g. `session`), plus pure-Python tools.

The CLI needs **only the Python standard library**. Commands that depend on the
original runtime — a Playwright browser, headless RL training, paid media keys —
are detected and reported as structured `NOT_RUN` reports rather than faked, so
the tool stays honest and testable on a machine without Node.

## Install / run

```sh
cd BookerGameStudio
pip install -e .            # optional; installs the `bgs` and `game-studio` console scripts
# or run straight from the source tree:
python -m ga_cli --help
```

The tool installs under two names: **`bgs`** (short) and **`game-studio`**
(long alias) — both run the same entry point. From the source tree, `python -m
ga_cli` is equivalent to `bgs`.

Exit-code contract: `0` pass · `1` a check failed / NOT_RUN · `2` usage error.

## Command tour

```sh
bgs where                       # the installed harness directory
bgs version                     # bgs version

# guided loop
bgs start my-game "a bakery shift where I pick the sorting rule per ticket"
bgs next my-game

# scaffold a playable starter
bgs init my-game --id my-game --title "My Game" --template room-management
bgs serve my-game              # real local preview (loopback HTTP)
bgs verify my-game             # pure suites run; browser suites report NOT_RUN
bgs spec-check my-game --lint  # validate requirements.json
bgs build-id my-game           # playable-identity digest

# art / assets / styles
bgs art bible my-game
bgs art prompt my-game keyart
bgs art tier my-game
bgs art critique my-game --provider minimax-m4 --image qa/shots/frame.png --yes
bgs assets check my-game
bgs styles list | bgs styles --serve

# agents / training (Node/RL-gated → structured NOT_RUN)
bgs env my-game
bgs arena my-game --policies random,greedy
bgs runcard my-game

# catalogue
bgs registry check .
bgs publish my-game --registry registry.json
bgs hub --root .

# reviews
bgs session review my-game --host manual
bgs doctor                     # workspace + host availability
```

## What runs in pure Python vs. what is gated

| Runs fully here | Gated (needs the Node harness / providers) |
| --- | --- |
| `where` `version` `help` | `serve --lang` full runtime, `checkpoint`, `shots`, `record`, `judge`, `replay`, `export` |
| `init` (starter scaffold) | `init --adopt` (binding authored content) |
| `serve` (static preview) | `env` `arena` `window` `evolve` `wrap` (headless rules + RL) |
| `verify` — spec, assets, production, build; browser suites → `NOT_RUN` | the browser-driven suites |
| `spec-check` `build-id` `playtest-summary` `blind-pack/import` `trust` `content check` | `validate` `playtest` `checkpoint` `shots` `record` `judge` |
| `registry check` `publish` `hub` `pack` (covers) | `pack --gif`, `showcase`, `mod *` |
| `styles list/check/serve` | `assets gen/fetch/import`, `art gen/add/search/use/make/process` |
| `art critique` — a real MiniMax M4 call via `llm.ask_minimax` (paid, needs `MINIMAX_API_KEY` + `--yes`) | `session … --run` (needs a coding-agent host) |
| `session <kind> --host manual` (prepare) | `session … --run` (needs a coding-agent host) |

## Layout

```
ga_cli/
  __main__.py        # entry: build parser, register_all(subparsers), dispatch
  __init__.py        # package metadata + HARNESS_DIR
  util.py            # generic helpers (I/O, hashing, templating, exit codes)
  runtime.py         # domain layer (Package, serve, gates, host rosters)
  llm.py             # LLM client layer (stdlib urllib): chat_completion + ask_minimax
  command_meta.py    # command table + help rendering
  subcommands/       # one module per command, each exposes reg_subparser
tests/test_cli.py    # in-process end-to-end tests
```

## Tests

```sh
pip install pytest
python -m pytest -q
```

## License

MIT. The Game-Anything project and its bundled components are MIT; this is an
independent Python port of the CLI surface.
