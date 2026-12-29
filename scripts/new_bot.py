#!/usr/bin/env python3
"""从 system/bots/_template 生成新专家骨架到 workspace/bots/<role>（只生成本地文件，不提交 Git；跨平台）。

用法：python scripts/new_bot.py ROLE [--title "中文名"] [--risk TIERS]
  ROLE     专家 ID：小写字母开头，只含小写字母、数字、短横线，2～32 位（如 data-engineer、copywriter）
  --title  角色名称，写入 SOUL.md 标题（默认等于 ROLE）
  --risk   风险等级（默认 readonly），可单选或用逗号组合多个能力（如 doc,collab 或 dev,ops）：
             readonly 只读分析 · doc 文档/文案创作 · dev 代码与脚本开发 · collab 外部协同与发布 · ops 服务器/集群运维
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402
from _common import (  # noqa: E402
    BOTS_DIR, REPO_DIR, SYSTEM_BOTS_DIR, ConfigError, check_system, check_workspace, die, is_link, python_cmd,
    read_text, setup_console, write_text,
)

ROLE_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
RISKS = ("readonly", "doc", "dev", "collab", "ops")
RISK_LABELS = {
    "readonly": "只读",
    "doc": "文档创作",
    "dev": "开发",
    "collab": "外部协同与发布",
    "ops": "运维",
}
PERM_SUBDIRS = {"doc", "dev", "collab", "ops"}
MANAGED_PERM_FILES = {"claude-settings.example.json", "opencode.example.json", "codex-config.example.toml"}
SPLIT_RE = re.compile(r"[,，;；\s]+")
ITEM_RE = re.compile(r"^(\d+)\.\s+(.*)$")
TEMPLATE = SYSTEM_BOTS_DIR / "_template"


def _ignore_template_dirs(src: str, names: list) -> set:
    p = Path(src)
    if p == TEMPLATE:
        return {"boundaries"} & set(names)
    if p == TEMPLATE / "permissions":
        return PERM_SUBDIRS & set(names)
    return set()


def parse_risks(raw: str) -> List[str]:
    tokens = [t.strip().lower() for t in SPLIT_RE.split(raw or "") if t.strip()]
    if not tokens:
        die(f"--risk 不能为空（可选：{' / '.join(RISKS)}，可用逗号组合如 doc,collab）")
    for t in tokens:
        if t not in RISKS:
            die(f"未知的 --risk 档位：{t}（可选：{' / '.join(RISKS)}，可用逗号组合如 doc,collab）")
    unique = sorted(set(tokens), key=RISKS.index)
    if "readonly" in unique and len(unique) > 1:
        die("readonly 不能与其他风险等级组合使用（若需写文档或代码，请直接用 --risk doc 或 --risk dev）")
    return unique


def _parse_boundary_file(path: Path) -> Tuple[List[str], List[str]]:
    """提取 boundaries/<tier>.md 中的引用说明行（> ...）和编号条目列表（保留多行缩进）。"""
    quotes: List[str] = []
    items: List[str] = []
    for raw in read_text(path).splitlines():
        line = raw.rstrip()
        if not line or line.startswith("## "):
            continue
        if line.startswith(">"):
            quotes.append(line)
            continue
        m = ITEM_RE.match(line)
        if m:
            items.append(m.group(2))
        elif items and raw[:1].isspace():
            items[-1] = items[-1] + "\n" + line
    return quotes, items


def render_boundaries(tiers: Sequence[str]) -> str:
    """单选时原样使用模板；多档组合时消解冲突条目并去重重新编号。"""
    if len(tiers) == 1:
        return read_text(TEMPLATE / "boundaries" / f"{tiers[0]}.md")

    tier_set: Set[str] = set(tiers)
    label_str = " + ".join(RISK_LABELS[t] for t in tiers)
    if "ops" in tier_set:
        out_lines = [f"## 权限分级与操作边界（风险等级：{label_str}，最高优先级）"]
    else:
        out_lines = [f"## 操作边界（风险等级：{label_str}）"]

    quotes_all: List[str] = []
    merged_items: List[str] = []
    seen_items: Set[str] = set()

    for t in tiers:
        quotes, items = _parse_boundary_file(TEMPLATE / "boundaries" / f"{t}.md")
        if t == "ops" and quotes:
            quotes_all.extend(quotes)
        for item in items:
            # 1. doc 与 dev 同时存在时，本地文件范围与编译命令由 dev 接管
            if t == "doc" and "dev" in tier_set:
                if "只在当前工作目录内新建和编辑文档" in item or "不执行编译、部署" in item:
                    continue
            # 2. doc 与 ops/collab 组合时消解重叠句
            if t == "doc" and "不执行编译、部署" in item:
                if "ops" in tier_set:
                    continue
                if "collab" in tier_set:
                    item = "不执行编译、部署、系统管理等工程命令。"
            # 3. dev 与 ops 同时存在时，去掉 dev 中“不连接、不操作任何生产环境”的互斥限制
            if t == "dev" and "ops" in tier_set and "不连接、不操作任何生产环境" in item:
                continue

            norm = item.strip()
            if norm not in seen_items:
                seen_items.add(norm)
                merged_items.append(item)

    if quotes_all:
        out_lines.append("")
        out_lines.extend(quotes_all)
        out_lines.append("")

    for idx, item in enumerate(merged_items, 1):
        out_lines.append(f"{idx}. {item}")
    return "\n".join(out_lines) + "\n"


def _unique_extend(dst: List[str], items: Sequence[str]) -> None:
    seen = set(dst)
    for x in items:
        if x not in seen:
            seen.add(x)
            dst.append(x)


def _merge_claude_permissions(tpl_dirs: Sequence[Path]) -> str:
    add_dirs: List[str] = []
    allows: List[str] = []
    asks: List[str] = []
    denies: List[str] = []
    for d in tpl_dirs:
        f = d / "claude-settings.example.json"
        if not f.is_file():
            continue
        perm = json.loads(read_text(f)).get("permissions", {})
        _unique_extend(add_dirs, perm.get("additionalDirectories", []))
        _unique_extend(allows, perm.get("allow", []))
        _unique_extend(asks, perm.get("ask", []))
        _unique_extend(denies, perm.get("deny", []))

    deny_set = set(denies)
    final_ask = [x for x in asks if x not in deny_set]
    blocked = deny_set | set(final_ask)
    final_allow = [x for x in allows if x not in blocked]
    merged = {
        "permissions": {
            "additionalDirectories": add_dirs,
            "allow": final_allow,
            "ask": final_ask,
            "deny": denies,
        }
    }
    return json.dumps(merged, ensure_ascii=False, indent=2) + "\n"


def _merge_opencode_permissions(tpl_dirs: Sequence[Path]) -> str:
    rank = {"allow": 1, "ask": 2, "deny": 3}
    edit_mode = "allow"
    order: List[str] = []
    verdicts: Dict[str, str] = {}
    schema = "https://opencode.ai/config.json"

    for d in tpl_dirs:
        f = d / "opencode.example.json"
        if not f.is_file():
            continue
        data = json.loads(read_text(f))
        schema = data.get("$schema", schema)
        perm = data.get("permission", {})
        if perm.get("edit") == "ask":
            edit_mode = "ask"
        for pat, v in perm.get("bash", {}).items():
            if pat == "*":
                continue
            if pat not in verdicts:
                order.append(pat)
                verdicts[pat] = v
            elif rank.get(v, 2) > rank.get(verdicts[pat], 2):
                verdicts[pat] = v

    # OpenCode 后面的规则覆盖前面的：按 allow -> ask -> deny 顺序落盘，确保 deny 优先级最高
    bash_map: Dict[str, str] = {"*": "ask"}
    for target_v in ("allow", "ask", "deny"):
        for pat in order:
            if verdicts[pat] == target_v:
                bash_map[pat] = target_v

    merged = {"$schema": schema, "permission": {"edit": edit_mode, "bash": bash_map}}
    return json.dumps(merged, ensure_ascii=False, indent=2) + "\n"


def _merge_codex_permissions(active_tiers: Sequence[str], tpl_dirs: Sequence[Path]) -> str:
    untrusted = False
    for d in tpl_dirs:
        f = d / "codex-config.example.toml"
        if f.is_file() and 'approval_policy = "untrusted"' in read_text(f):
            untrusted = True
            break
    policy = "untrusted" if untrusted else "on-request"
    policy_note = (
        "# untrusted：受信任只读命令外的操作均需人工批准（组合权限取更严格的一档）"
        if policy == "untrusted"
        else "# on-request：沙箱内允许常规文件编辑与本地命令，越界/高危操作前请求人工批准"
    )
    label_str = " + ".join(RISK_LABELS[t] for t in active_tiers)
    profile_name = "-".join(active_tiers)
    return (
        f"# 复合专家（{label_str}）Codex 配置示例（不含任何 token / MCP 凭证，切勿把带凭证的配置提交进仓库）\n"
        f"# 用法：合并进 ~/.codex/config.toml，或作为 profile 使用：\n"
        f"#   [profiles.{profile_name}] 下放同样的键，启动时 codex --profile {profile_name}\n"
        "# 字段以本机 Codex 版本文档为准：codex --help / 官方 config 文档。\n\n"
        f"{policy_note}\n"
        f'approval_policy = "{policy}"\n\n'
        "# workspace-write：只能写当前工作区及 writable_roots\n"
        'sandbox_mode = "workspace-write"\n\n'
        "[sandbox_workspace_write]\n"
        "# 默认禁止联网；需要访问外部接口/集群或查资料时按会话放开\n"
        "network_access = false\n"
        "# 允许专家直接编辑记忆文件（填绝对路径）\n"
        'writable_roots = ["/Users/<you>/my-ai-agents/workspace/bots/{{ROLE}}"]\n'
    )


def build_permissions(tiers: Sequence[str], dest_perm: Path) -> None:
    active = [t for t in tiers if t != "readonly"]
    if not active:
        return
    tpl_dirs: List[Path] = []
    for t in active:
        p = TEMPLATE / "permissions" / t
        if not p.is_dir():
            die(f"缺少权限模板目录 system/bots/_template/permissions/{t}")
        tpl_dirs.append(p)

    dest_perm.mkdir(parents=True, exist_ok=True)
    if len(active) == 1:
        for f in sorted(tpl_dirs[0].iterdir()):
            if f.is_file():
                shutil.copy2(str(f), str(dest_perm / f.name))
        return

    write_text(dest_perm / "claude-settings.example.json", _merge_claude_permissions(tpl_dirs))
    write_text(dest_perm / "opencode.example.json", _merge_opencode_permissions(tpl_dirs))
    write_text(dest_perm / "codex-config.example.toml", _merge_codex_permissions(active, tpl_dirs))
    for d in tpl_dirs:
        for f in sorted(d.iterdir()):
            if f.is_file() and f.name not in MANAGED_PERM_FILES:
                shutil.copy2(str(f), str(dest_perm / f.name))


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser(description="从模板生成新专家骨架")
    ap.add_argument("role", help="专家 ID，如 data-engineer、copywriter")
    ap.add_argument("--title", help="角色名称（默认等于 role）")
    ap.add_argument(
        "--risk",
        default="readonly",
        help="readonly / doc / dev / collab / ops，可单选或用逗号组合（如 doc,collab），默认 readonly",
    )
    args = ap.parse_args()

    role = args.role
    if not ROLE_RE.match(role):
        die(f"role 格式不合法：{role}（需匹配 ^[a-z][a-z0-9-]{{1,31}}$）")
    tiers = parse_risks(args.risk)
    risk_str = ",".join(tiers)
    root = BOTS_DIR.parent.parent
    try:
        check_system(TEMPLATE.parent.parent)
        check_workspace(root)
    except ConfigError as exc:
        die(str(exc))
    if is_link(BOTS_DIR) or is_link(TEMPLATE):
        die("workspace/bots/ 和专家模板目录不能是链接")
    if not TEMPLATE.is_dir():
        die("缺少模板目录 system/bots/_template")
    dest = BOTS_DIR / role
    if dest.exists():
        die(f"workspace/bots/{role} 已存在，如需修改请使用 update-bot 技能")
    # copytree、权限模板和边界文件都会读取链接目标，复制前统一拒绝。
    for path in TEMPLATE.rglob("*"):
        if is_link(path):
            die(f"专家模板内部不能含链接：{path.relative_to(TEMPLATE)}")
    title = args.title or role

    boundaries = render_boundaries(tiers)
    shutil.copytree(str(TEMPLATE), str(dest), ignore=_ignore_template_dirs)
    build_permissions(tiers, dest / "permissions")

    # 替换占位符
    for f in dest.rglob("*"):
        if not f.is_file():
            continue
        text = read_text(f)
        new = re.sub(r"\{\{BOUNDARIES\}\}\r?\n?", lambda _m: boundaries, text)
        new = new.replace("{{ROLE}}", role).replace("{{TITLE}}", title).replace("{{RISK}}", risk_str)
        if new != text:
            write_text(f, new)

    catalog.refresh_index(root)
    print(f"✓ 已创建 workspace/bots/{role}（风险等级：{risk_str}）")
    for f in sorted(p for p in dest.rglob("*") if p.is_file()):
        print(f"    {f.relative_to(REPO_DIR).as_posix()}")
    py = python_cmd()
    print(f"""
下一步：
  1. 补全 workspace/bots/{role}/SOUL.md 中 <!-- create-bot: ... --> 标记处的内容（或交给 create-bot 技能起草）
  2. 体检：{py} scripts/lint_bot.py {role}
  3. 调用：在任意会话直接对 AI 说“use-bot {role} ...”即可按需调用（或串联多个专家协作）
  4. 预览专家改动：{py} scripts/sync.py --push --scope bots -n
  5. 确认后上传专家：{py} scripts/sync.py --push --scope bots -m "feat({role}): create bot\"""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
