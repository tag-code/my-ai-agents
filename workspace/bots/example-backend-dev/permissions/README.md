# permissions · 工具层权限

这里放该专家的工具层权限配置示例（Claude Code / Codex / OpenCode 等），作为 `SOUL.md` 红线之外的第一道防线。示例文件不含任何凭证，合并到实际配置前请对照本机工具版本检查字段。

`python scripts/new_bot.py` 会按 `--risk`（支持单选或逗号组合，如 `--risk doc,collab`）自动复制或合并参考示例：

| 风险等级 | 复制来源 | 说明 |
|---|---|---|
| `readonly` | 不复制 | 建议在工具里只开放读取类权限，所有命令都需确认 |
| `doc` | `workspace/bots/_template/permissions/doc/` | 允许新建/编辑本地文档，仅放行基础查看命令，不含代码编译白名单 |
| `dev` | `workspace/bots/_template/permissions/dev/` | Claude / OpenCode 测试和构建命令白名单、Codex `workspace-write`，禁止 push、`reset --hard`、读 `.env` |
| `collab` | `workspace/bots/_template/permissions/collab/` | 外部协同与发布：编辑与外部 CLI 默认 `ask`（人工确认），禁止高危删除与泄密命令 |
| `ops` | `workspace/bots/_template/permissions/ops/` | Claude / OpenCode 的 allow / ask / deny 四级命令分级、Codex `untrusted`、K8s 只读 RBAC |

多档位组合时（如 `--risk doc,collab`、`--risk dev,ops`），脚本按**“黑名单（`deny`）优先、审批策略取更严”**自动合成一份配置。复制后请按实际场景调整 allow 列表；运维场景务必配合 `k8s-readonly-rbac.yaml` 使用只读账号，协同/发布场景注意保留 MCP 与外部工具的调用审批。

Antigravity、Gemini CLI 等暂无命令级权限示例：在工具设置里开启命令审批，并依靠 `SOUL.md` 红线兜底。
