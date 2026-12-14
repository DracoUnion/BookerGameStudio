"""The command table and help rendering (port of ``command-meta.mjs``).

Drives ``bgs help`` / ``bgs help --all`` and each subcommand's argparse epilog.
"""

from __future__ import annotations

from .runtime import STUDIO_ROLES

# name -> (usage, description, flags, prerequisites)
COMMANDS: dict[str, tuple[str, str, str, str]] = {
    "help": ("", "Show commands and usage.", "all", ""),
    "where": ("", "Print the installed harness directory.", "", ""),
    "version": ("", "Print the bgs version.", "", ""),
    "start": ('<dir> "<request>"',
              "Start a game from the person's exact words, or polish an existing game.",
              "lang= again polish-scope= polish-from= json",
              "Run ``bgs next <dir>`` after each step."),
    "next": ("<dir>", "Check the current step of a game and print what to do next.",
             "json preview delivered= classroom-export= classroom-link=", ""),
    "init": ("<dir>", "Create a game from a template, or adopt one into a project.",
             "id= title= engine= template= theme= pack= content= knowledge= title-zh= style= style-overrides= adopt realtime",
             "``plain`` is the browser starter engine."),
    "styles": ("", "List, check, compare or select style packs.",
               "list serve check question deal match= lang= out= engine= json", ""),
    "serve": ("<dir>", "Serve a frozen playable build at a local address. ``--raw`` serves a directory as-is.",
              "raw lang= json port=", ""),
    "verify": ("<dir>", "Run six player-facing checks and write qa/verification.json.",
               "json only= details profile= level= path-shots trusted-package", "Install the package's browser for the browser suites."),
    "spec-check": ("<dir>", "Check the requirements contract. ``--lint`` only reads the contract.", "json lint", ""),
    "build-id": ("<dir>", "Print playable identity for an evidence record.", "json", ""),
    "playtest-summary": ("<session.json>", "Summarize a first-play diagnostic session.", "json", ""),
    "validate": ("<dir>", "Check launch, rendering, inputs and basic play.", "json only=", "Install the package's browser."),
    "playtest": ("<dir>", "Measure outcomes, difficulty, rule fidelity and dominant strategies.", "json only=", ""),
    "checkpoint": ("<dir> style|greybox", "Show the art and live first move or the two-minute playtest.",
                   "verdict= note= json", "Install the package's browser."),
    "shots": ("<dir>", "Capture a winning path or fallback losing run.", "opening art json", "Install the package's browser."),
    "record": ("<dir>", "Record a played run and contact sheet.", "json seed= round= losing outcome= lang= ffmpeg=", "Install the package's browser."),
    "art-check": ("<dir>", "Check asset provenance and visual evidence.", "json only=", ""),
    "art-shots": ("<dir>", "Capture a fixed art-review shot set.", "round= all", "Install the package's browser."),
    "art-board": ("<dir>", "Build the local art review board.", "json", ""),
    "blind-pack": ("<dir>", "Prepare an isolated normal-play review.", "out=", ""),
    "blind-import": ("<pack> <dir>", "Import the bound playtest and screenshots.", "json", ""),
    "judge": ("<dir>", "Score a build's stills vs a question via OpenAIClient.", "image= prompt= json", "Set -k/-H/-vm (or -m)."),
    "chat": ('"<request>"', "Run an open LLM tool-calling loop via OpenAIClient.", "dir= json", "Set -k/-m and the sampling globals."),
    "derive": ("<dir>", "Derive a new image from a reference via OpenAIClient.call_iti.", "as= prompt= image= json", "Set -k/-H and the image model."),
    "trust": ("<dir>", "Approve reviewed local policies for verification.", "policy= list revoke json", ""),
    "replay": ("<dir> <file>", "Replay an evaluator-only divergence file.", "json", "Install the package's browser."),
    "export": ("<dir>", "Create a verified offline ZIP or single HTML file and a receipt.", "format= out= evidence-dir=", "Install Chromium."),
    "pack": ("<dir>", "Compose localized store covers and optionally capture a gameplay GIF.",
             "json gif= from= to= seed= lang= size= fps= skip-covers keyart", "Install the package's browser."),
    "showcase": ("<plan.json>", "Build a local storefront kit.", "out= game= json", "Install ffmpeg."),
    "publish": ("<dir>", "Register a portfolio submission or use ``--preview`` for a local listing.",
                "registry= level= preview? standalone-root= evidence-root= json", ""),
    "registry": ("check [root]", "Validate community or local preview listings.", "registry= standalone-root= evidence-root= preview? json", ""),
    "hub": ("", "Serve the workspace catalogue and isolated game origins.", "root= standalone-root= preview-registry= port=", "Local preview uses loopback."),
    "doctor": ("[<dir>]", "Check the current workspace, package browser and installed host entries.",
               "host= require-browser require-cli-reviewer json", "Use ``--host <id>`` to require an automated reviewer."),
    "env": ("<dir>", "Serve the environment over JSON Lines or loopback HTTP.", "http=", "Node.js and headless game rules."),
    "arena": ("<dir>", "Evaluate policies on fixed seeds or a named split.",
              "policies= checkpoints= seeds= n= split= scenario= difficulty= json", "Node.js and headless game rules."),
    "window": ("<dir>", "Find tasks within the 20–80% success window.", "policy= opponent= n= split= json", "Node.js and headless game rules."),
    "evolve": ("<dir>", "Revise policies against disjoint training and selection tasks.",
               "champion= reviser= out= generations= json", "Node.js and headless game rules."),
    "runcard": ("[<dir>]", "Export the run card and evaluation evidence.", "out= policies= seeds= capability= json", "Node.js and headless game rules."),
    "wrap": ("<dir>", "Probe an existing browser game or adapt it for agents.", "out= adapter= probe json", ""),
    "edit": ("<dir>", "Open the local content editor.", "json", ""),
    "content": ("check <dir>", "Validate authored levels and content packs.", "json", ""),
    "assets": ("lines|check|fetch|import|gen|providers", "Asset provenance, availability and generation.", "json", ""),
    "art": ("bible|prompt|tier|plan|gen|add|search|use|make|process|assemble|critique|studio|recipes",
            "The generated-art workflow.", "json", "Media actions need a provider key or ffmpeg."),
    "style": ("refresh <dir>", "Refresh a package's installed style manifest.", "json", ""),
    "team": ("<dir>", "Inspect the studio team or prepare a plan from a profile.", "profile= plan lang= json", ""),
    "mod": ("init|remix|release|plan|build|verify|match", "Build and publish an always-on enhancement mod.", "template= id= json preview?", "Requires zip/unzip."),
    "session": ("review|art-review|blind|<role>", "Prepare or import an independent review.",
                "host= model= run trusted-package builder= out= finish= json", ""),
}

MAIN = ["start", "next", "serve", "verify", "doctor"]
HELP_GROUPS: list[tuple[str, list[str]]] = [
    ("Look and art", ["styles", "art-check", "art-shots", "art-board", "art", "assets"]),
    ("Build", ["init", "team", "edit", "content", "shots", "record", "build-id", "where", "version"]),
    ("Check and review", ["checkpoint", "validate", "playtest", "playtest-summary", "spec-check", "replay", "judge", "blind-pack", "blind-import", "session", "trust"]),
    ("Agents and training", ["env", "arena", "window", "evolve", "runcard", "wrap"]),
    ("Share and publish", ["export", "pack", "showcase", "publish", "hub", "registry"]),
    ("Mods for games you own", ["mod"]),
]


def _line(name: str) -> str:
    usage = COMMANDS[name][0]
    return f"  {name} {usage}".rstrip().ljust(36) + " " + COMMANDS[name][1]


def render_help(all: bool = False) -> str:
    if all:
        out = ["bgs <command> [--help]", ""]
        for name in COMMANDS:
            if name in ("help", "session"):
                continue
            usage, desc, flags, prereq = COMMANDS[name]
            options = " ".join("--" + f.replace("=", " <v>").replace("*", " <v> (repeatable)")
                               for f in flags.split() if f)
            out.append(f"bgs {name} {usage}".rstrip())
            out.append(f"  {desc}")
            if options:
                out.append(f"  Options: {options}")
            if prereq:
                out.append(f"  {prereq}")
            out.append("")
        out.append(f"Studio roles: {', '.join(STUDIO_ROLES)}")
        return "\n".join(out)

    out = ["bgs <command> [--help]", "",
           "Start here. Make a game from one request, then follow ``bgs next`` until it says hand over:"]
    out += [_line(n) for n in MAIN if n in COMMANDS]
    out.append("")
    out.append("You rarely type the rest: ``bgs next`` names each one when its step needs it.")
    listed = {"help", "session", *MAIN, *[n for _, ns in HELP_GROUPS for n in ns]}
    rest = [n for n in COMMANDS if n not in listed]
    for title, names in HELP_GROUPS:
        out.append(f"  {title}: {', '.join(n for n in names if n in COMMANDS)}")
    if rest:
        out.append(f"  Other: {', '.join(rest)}")
    out.append("")
    out.append("``bgs <command> --help`` shows one command; ``bgs help --all`` shows every command.")
    return "\n".join(out)
