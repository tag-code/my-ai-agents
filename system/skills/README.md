# skills · 通用技能

系统内置技能存放在 `system/skills/`（随开放仓升级），用户自建或收编的技能存放在 `workspace/skills/`（随使用仓跨设备同步）。链接时**先链接内置 `system/skills/`，再链接 `workspace/skills/`**（同名时以 `workspace/skills/` 为准）。每个技能一个目录：

```text
workspace/skills/
└── <skill-name>/          # 小写短横线命名，如 k8s-pod-triage
    ├── SKILL.md           # 必需：frontmatter + 使用说明
    └── scripts/           # 可选：配套脚本
```

`SKILL.md` 开头必须有 frontmatter，`description` 写清楚“做什么、什么时候用”，Agent 会靠它判断是否加载：

```markdown
---
name: k8s-pod-triage
description: 排查 K8s Pod 异常（CrashLoopBackOff、OOMKilled、Pending）。用户提到 Pod 起不来、频繁重启时使用。
---
```

[`system/agents.json`](../agents.json) 预置了支持这种格式的 Claude Code、Codex、Antigravity、OpenCode 和 DeepSeek Harness（用户可在 `workspace/agents.json` 中按需新增或覆盖自定义智能体）。用 `python scripts/link_skills.py --agents dsh` 可把技能链接到 DeepSeek Harness 的默认目录 `~/.dsh/skills/`。其他目录可用 `--dir` 指定。以 `_` 开头的目录（如 `_template`）不会被链接。

新建用户技能：`cp -r system/skills/_template workspace/skills/<skill-name>`，再改写 `SKILL.md`。

## 把本地已安装的技能收编入库（上传 Git）

如果你在智能体目录（如 `~/.claude/skills/`、`~/.gemini/config/skills/`）里新装或自己写了一个技能，想把它纳入本仓库统一用 Git 备份和跨机同步，**不需要手动搬文件夹**，两步即可：

```bash
# 1. 收编到 workspace/skills/，跳过嵌套的 .git，原位置换成软链接
python scripts/link_skills.py --adopt                        # 方式 A：自动扫描本机未入库技能，输入编号勾选
python scripts/link_skills.py --adopt my-skill --saved       # 方式 B：直接按技能名收编，并同步软链给本机其他常用工具

# 2. 预览技能范围内的所有改动，确认后再上传
python scripts/sync.py --push --scope skills -n
python scripts/sync.py --push --scope skills -m "feat(skills): add my-skill"
```

技能入口可以是软链接或目录联接。技能内部含有链接时，脚本会停止收编该技能，以免把其他目录中的文件带入仓库。多个来源同名时，请指定一个来源路径。即使加上 `--force`，也不能在同一批中收编多个同名来源。

## 在不同电脑间同步

可以直接说“把云端的全部档案更新到这台电脑”“上传全部档案到云端”或“让两边保持一致”。[`manage-agents`](manage-agents/SKILL.md) 会根据意思选择下载、上传或单次双向同步。默认范围 `all` 包含个人档案、项目档案、专家、技能和智能体注册表，下载时还接收文档和模板。说“只从云端更新专家和技能”即可限定范围。

## 内置技能

从本机的 `INDEX.md` 定位专家、记忆条目、案例和技能文件。索引缺失时也可以在仓库根目录运行 `python scripts/catalog.py --search "关键词"` 实时查找。手动增删或修改技能后，运行 `python scripts/catalog.py --write` 刷新索引。`sync.py` 同步成功后会自动生成或更新索引。

查看、更新或忘记跨专家的个人偏好、长期信息和项目架构档案，可直接用 `manage-agents`，无需指定专家。只同步个人档案可用 `--scope profile`，只同步项目档案可用 `--scope projects`。

| 技能 | 用途 |
|---|---|
| `use-bot` | **用专家**：列出全部可用专家、在任意会话一键召唤单个专家干活并总结，或串联多个专家顺序接力（如“开发专家完成后交付给测试专家”） |
| `create-bot` | **建专家**：问清职责和风险等级 → 调用 `python scripts/new_bot.py` 生成骨架 → 起草 SOUL.md → 体检 |
| `update-bot` | **养专家**：修改人设或红线（只能收紧，放宽需单独确认）、记忆瘦身、调用 `python scripts/lint_bot.py` 体检 |
| `manage-agents` | **管仓库**，负责个人档案、项目架构档案、索引检索、跨电脑同步、初始化、收编本地技能与环境体检 |

约定：
- 脚本默认只读；有副作用的步骤要在 SKILL.md 中标注，并遵守各专家 SOUL.md 的权限分级。
- 不在技能里写任何凭证，用环境变量名代替。
