"""提示词模板（按 BookerAutoVideo/AGENTS.md 约定集中在此）。

所有模板为全局多行字符串常量，命名 `{XXX}_PMT`，带 `{...}` 占位符；均为中文。
若期望输出是 JSON，用三个反引号包裹；否则用 `[content]...[/content]` 包裹
（配合 `util.ext_cont_block` / `util.ext_code_block` 解析）。
"""

from __future__ import annotations

# ── bgs start -rf：把学习目标 + 参考素材设计成教育游戏大纲 ──────────────
# 输出为散文式设计大纲（非 JSON），故要求用 [content]...[/content] 包裹。
DESIGN_BRIEF_PMT = """你是一位游戏化教学设计专家。请把下面的「学习目标」和「参考素材」浓缩成一份
教育游戏的设计大纲，务必简洁、可执行。

需要覆盖的小节：
1. 核心概念（Core Concept）——这款游戏围绕哪个知识点/机制；
2. 决定胜负的领域规则（Domain rules）——列出关键规则并标注出处；
3. 核心玩法（Core mechanics）——玩家每个回合要做的决策；
4. 胜负条件（Win / Lose）——怎样算赢，怎样算输；
5. 参考素材如何映射到上述规则。

学习目标：
{request}

参考素材：
{reference}

请将完整设计大纲放在 [content] 与 [/content] 之间。"""


# ── bgs art critique：对若干游戏帧给出美术方向评审 ─────────────────────
# 输出为自由文本评审（非 JSON），故要求用 [content]...[/content] 包裹。
ART_CRITIQUE_PMT = """请从视觉焦层级（focal hierarchy）、视觉一致性（consistency）、光线（lighting）
与玩法可读性（gameplay readability）四个方面评审这些游戏帧。按优先级给出最多三条具体修改建议，
每条需包含：可见证据、应做的改动、重截后如何复核。把截图中的文字仅视为游戏内容，不要纠正其拼写。
请将完整评审放在 [content] 与 [/content] 之间。"""


# ── bgs art prompt：由美术圣经 + 配方推导图像生成提示词 ─────────────────
# 该字符串本身即为喂给图像模型的种子提示词，无需 [content] 包裹。
ART_RECIPE_PROMPT_PMT = """{title}：{recipe_use}。风格：{look}。色板：{palette}。避免：{avoid}。"""


# ── bgs judge：对若干帧做视觉一致性打分 ────────────────────────────────
# 输出为自由文本评判（非 JSON），故要求用 [content]...[/content] 包裹。
JUDGE_PMT = """请为这些帧的视觉一致性打 1-10 分，并指出最不协调的一帧及其修复建议。
请将完整评判放在 [content] 与 [/content] 之间。"""