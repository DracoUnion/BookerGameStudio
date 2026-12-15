"""The command table and help rendering (port of ``command-meta.mjs``).

Drives ``bgs help`` / ``bgs help --all`` and each subcommand's argparse epilog.
"""

from __future__ import annotations

from .runtime import STUDIO_ROLES

# name -> (usage, description, flags, prerequisites)
COMMANDS: dict[str, tuple[str, str, str, str]] = {
    "help_cmd": ("", "显示命令与用法。", "all", ""),
    "where": ("", "输出已安装的工具目录。", "", ""),
    "version": ("", "输出 bgs 版本。", "", ""),
    "start": ('<dir> "<request>"',
              "按用户原话启动一个游戏，或润色已有游戏。",
              "lang= again polish-scope= polish-from= json",
              "每一步之后运行 ``bgs next <dir>``。"),
    "next": ("<dir>", "查看当前项目进度并给出下一步。",
             "json preview delivered= classroom-export= classroom-link=", ""),
    "init": ("<dir>", "从模板创建游戏，或采用到已有项目中。",
             "id= title= engine= template= theme= pack= content= knowledge= title-zh= style= style-overrides= adopt realtime",
             "``plain`` 是浏览器起始引擎。"),
    "styles": ("", "列出、校验、对比或选择风格包。",
               "list serve check question deal match= lang= out= engine= json", ""),
    "serve": ("<dir>", "在本地地址伺服冻结的可玩构建；``--raw`` 原样伺服目录。",
              "raw lang= json port=", ""),
    "verify": ("<dir>", "运行面向玩家的检查并写 qa/verification.json。",
               "json only= details profile= level= path-shots trusted-package", "为浏览器套件安装该包的浏览器。"),
    "spec-check": ("<dir>", "校验需求契约；``--lint`` 只读契约。", "json lint", ""),
    "build-id": ("<dir>", "输出可玩构建身份（用于证据记录）。", "json", ""),
    "playtest-summary": ("<session.json>", "汇总一场首玩诊断会话。", "json", ""),
    "validate": ("<dir>", "检查启动、渲染、输入与基础游玩。", "json only=", "安装该包的浏览器。"),
    "playtest": ("<dir>", "度量结果、难度、规则保真与主导策略。", "json only=", ""),
    "checkpoint": ("<dir> style|greybox", "展示美术与实时首步，或两分钟试玩。",
                   "verdict= note= json", "安装该包的浏览器。"),
    "shots": ("<dir>", "录制获胜路线或兜底的失败路线。", "opening art json", "安装该包的浏览器。"),
    "record": ("<dir>", "录制游玩过程并生成联系表。", "json seed= round= losing outcome= lang= ffmpeg=", "安装该包的浏览器。"),
    "art-check": ("<dir>", "校验资产来源与视觉证据。", "json only=", ""),
    "art-shots": ("<dir>", "抓拍固定的美术评审截图集。", "round= all", "安装该包的浏览器。"),
    "art-board": ("<dir>", "生成本地美术评审看板。", "json", ""),
    "blind-pack": ("<dir>", "准备一场隔离的常规游玩评审。", "out=", ""),
    "blind-import": ("<pack> <dir>", "导入绑定的试玩记录与截图。", "json", ""),
    "judge": ("<dir>", "经 OpenAIClient 按问题给构建截图打分。", "image= prompt= json", "设置 -k/-H/-vm（或 -m）。"),
    "chat": ('"<request>"', "经 OpenAIClient 运行开放工具调用循环。", "dir= json", "设置 -k/-m 及采样全局参数。"),
    "derive": ("<dir>", "经 OpenAIClient.call_iti 由参考图派生新图。", "as= prompt= image= json", "设置 -k/-H 及图像模型。"),
    "trust": ("<dir>", "批准已审查的本地策略用于校验。", "policy= list revoke json", ""),
    "replay": ("<dir> <file>", "重放仅限评估器使用的分歧文件。", "json", "安装该包的浏览器。"),
    "export": ("<dir>", "创建经校验的离线 ZIP 或单文件 HTML 及回执。", "format= out= evidence-dir=", "安装 Chromium。"),
    "pack": ("<dir>", "合成本地化商店封面，可选抓取游玩 GIF。",
             "json gif= from= to= seed= lang= size= fps= skip-covers keyart", "安装该包的浏览器。"),
    "showcase": ("<plan.json>", "生成本地商店素材包。", "out= game= json", "安装 ffmpeg。"),
    "publish": ("<dir>", "登记作品集提交；或用 ``--preview`` 生成本地列表。",
                "registry= level= preview? standalone-root= evidence-root= json", ""),
    "registry": ("check [root]", "校验社区或本地预览列表。", "registry= standalone-root= evidence-root= preview? json", ""),
    "hub": ("", "伺服工作区目录与各游戏隔离源。", "root= standalone-root= preview-registry= port=", "本地预览使用环回地址。"),
    "doctor": ("[<dir>]", "检查当前工作区、浏览器包与已安装宿主条目。",
               "host= require-browser require-cli-reviewer json", "以 ``--host <id>`` 要求自动评审器。"),
    "env": ("<dir>", "以 JSON Lines 或环回 HTTP 伺服环境。", "http=", "Node.js 与无头游戏规则。"),
    "arena": ("<dir>", "在固定种子或指定 split 上评估策略。",
              "policies= checkpoints= seeds= n= split= scenario= difficulty= json", "Node.js 与无头游戏规则。"),
    "window": ("<dir>", "找出成功率落在 20–80%% success window.", "policy= opponent= n= split= json", "Node.js 与无头游戏规则。"),
    "evolve": ("<dir>", "用不相交的训练集与选择集修订策略。",
               "champion= reviser= out= generations= json", "Node.js 与无头游戏规则。"),
    "runcard": ("[<dir>]", "导出行卡与评测证据。", "out= policies= seeds= capability= json", "Node.js 与无头游戏规则。"),
    "wrap": ("<dir>", "探测现有浏览器游戏，或为智能体做适配。", "out= adapter= probe json", ""),
    "edit": ("<dir>", "打开本地内容编辑器。", "json", ""),
    "content": ("check <dir>", "校验编写的关卡与内容包。", "json", ""),
    "assets": ("lines|check|fetch|import|gen|providers", "资产来源、可用性与生成。", "json", ""),
    "art": ("bible|prompt|tier|plan|gen|add|search|use|make|process|assemble|critique|studio|recipes",
            "生成式美术工作流。", "json", "媒体生成需要 provider 密钥或 ffmpeg。"),
    "style": ("refresh <dir>", "Refresh a package's installed style manifest.", "json", ""),
    "team": ("<dir>", "查看工作室成员，或由档案生成计划。", "profile= plan lang= json", ""),
    "mod": ("init|remix|release|plan|build|verify|match", "构建并发布常驻增强 Mod。", "template= id= json preview?", "需要 zip/unzip。"),
    "session": ("review|art-review|blind|<role>", "准备或导入一场独立评审。",
                "host= model= run trusted-package builder= out= finish= json", ""),
}

MAIN = ["start", "next", "serve", "verify", "doctor"]
HELP_GROUPS: list[tuple[str, list[str]]] = [
    ("美术与素材", ["styles", "art-check", "art-shots", "art-board", "art", "assets", "derive", "style"]),
    ("构建", ["init", "team", "edit", "content", "shots", "record", "build-id", "where", "version"]),
    ("检查与评审", ["checkpoint", "validate", "playtest", "playtest-summary", "spec-check", "replay", "judge", "blind-pack", "blind-import", "session", "trust"]),
    ("智能体与训练", ["env", "arena", "window", "evolve", "runcard", "wrap", "chat"]),
    ("分享与发布", ["export", "pack", "showcase", "publish", "hub", "registry"]),
    ("你自有游戏的 Mod", ["mod"]),
]


def _line(name: str) -> str:
    usage = COMMANDS[name][0]
    return f"  {name} {usage}".rstrip().ljust(36) + " " + COMMANDS[name][1]


def render_help(all: bool = False) -> str:
    if all:
        out = ["bgs <命令> [--help]", ""]
        for name in COMMANDS:
            if name in ("help_cmd", "session"):
                continue
            usage, desc, flags, prereq = COMMANDS[name]
            options = " ".join("--" + f.replace("=", " <v>").replace("*", " <v> (repeatable)")
                               for f in flags.split() if f)
            out.append(f"bgs {name} {usage}".rstrip())
            out.append(f"  {desc}")
            if options:
                out.append(f"  选项：{options}")
            if prereq:
                out.append(f"  {prereq}")
            out.append("")
        out.append(f"工作室角色：{', '.join(STUDIO_ROLES)}")
        return "\n".join(out)

    out = ["bgs <命令> [--help]", "",
           "从这里开始：从一句话做出一个游戏，然后跟随 ``bgs next`` 的指引，直到它提示可以交付："]
    out += [_line(n) for n in MAIN if n in COMMANDS]
    out.append("")
    out.append("其余命令几乎不用手敲：``bgs next`` 会在每一步需要时告诉你该用哪条命令。")
    listed = {"help_cmd", "session", *MAIN, *[n for _, ns in HELP_GROUPS for n in ns]}
    rest = [n for n in COMMANDS if n not in listed]
    for title, names in HELP_GROUPS:
        out.append(f"  {title}: {', '.join(n for n in names if n in COMMANDS)}")
    if rest:
        out.append(f"  其他：{', '.join(rest)}")
    out.append("")
    out.append("``bgs <命令> --help`` 查看单个命令；``bgs help --all`` 查看全部命令。")
    return "\n".join(out)
