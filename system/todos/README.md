# 轻量级跨设备待办事项空模板

`system/todos/` 只存放空模板。真实的跨设备 / 跨 Agent 待办事项保存在 `workspace/todos/`，日常默认**按需懒加载**（仅在询问手头待办、新增跟进项或勾选归档时读写）。请勿在空模板中填写具体待办。

## 首次启用

在个人使用仓根目录运行：

```bash
python scripts/catalog.py --init-todos
```

命令会在 `workspace/todos/` 不存在时复制 [TODOS.md](TODOS.md) 并生成本地索引 `workspace/todos/INDEX.md`；若 `workspace/todos/` 已存在则原样保留，不会覆盖已有记录。

## 冷热分离结构（防膨胀、省上下文）

```text
workspace/todos/
├── INDEX.md             # 本地自动生成的待办统计索引（Git 忽略，请勿手改）
├── TODOS.md             # 仅保留当前未完成 / 进行中的焦点事项（建议 ≤50 行）
└── archive/
    └── YYYY-MM.md       # 已完成事项按月归档（如 2026-12.md）
```

## 条目格式

每条待办占一行，采用标准 Markdown 复选框 + ISO 日期 + 可选标签（优先级 / 关联项目代号）：

- **待处理**：`- [ ] [2026-12-29][P1][order-center] 核对支付回调双阶段状态机幂等与压测`
- **进行中**：`- [-] [2026-12-29][P2] 整理跨集群只读 kubeconfig 轮换脚本`
- **已完成归档**（从 `TODOS.md` 移入 `archive/YYYY-MM.md`）：
  `- [x] [2026-12-29][P1][order-center] 核对支付回调双阶段状态机幂等与压测（完成于 2026-12-30）`

## 边界约定

- **记什么**：跨电脑、跨会话、跨仓库需要接力推进的焦点事项或排查跟进项。
- **不记什么**：几分钟内随手改完的单文件细碎代码步骤，以及任何明文密码、Token、私钥或真实内网连接串。

## 检索与跨电脑同步

- 按关键词、状态（`待办` / `进行中` / `已完成`）、月份或项目标签检索：`python scripts/catalog.py --search "order-center" --todos`
- 手动编辑后刷新本地索引：`python scripts/catalog.py --write`
- 跨电脑同步：默认 `--scope all` 自动包含 `workspace/todos/`，也可单独指定 `--scope todos`（仅同步 `TODOS.md` 与 `archive/YYYY-MM.md` 合规文件）。
