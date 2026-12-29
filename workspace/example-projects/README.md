# 项目架构档案空模板

`workspace/example-projects/` 只存放空模板。参与过的项目架构与内部设计保存在 `workspace/projects/<slug>/`，日常按需查阅、检索、生成本地索引和跨电脑同步都使用 `workspace/projects/`。请勿在空模板中填写具体项目信息。

## 新建项目档案

在使用仓根目录按项目代号（`<slug>`，建议小写英文加短横线，如 `order-center`）生成骨架：

```bash
python scripts/catalog.py --init-project order-center
```

命令会在 `workspace/projects/order-center/` 下复制 [PROJECT.md](PROJECT.md) 并刷新索引；若该项目目录已存在则原样保留，不会覆盖已有内容。

当某个项目的内部子系统或专题设计较复杂时，可参考 [TOPIC.md](TOPIC.md) 直接在同一项目目录下新建平级 Markdown 文件（例如 `workspace/projects/order-center/state-machine.md`），无需再套子目录。

## 记录边界（保持轻量、不过期）

- **应该记**：项目定位与个人职责、模块/服务边界、核心数据流或状态机、**看代码看不出来的关键设计取舍（为什么选 A 不选 B、踩过什么暗坑）**、跨项目可复用的模式。
- **不要记**：具体源码目录树、类名/行号、接口字段清单（易随代码改动过期），以及任何密钥、Token、账号密码、真实内网 IP 或数据库连接串。

## 检索与同步

- 按关键词检索项目设计：`python scripts/catalog.py --search "状态机" --projects`
- 手动编辑后刷新本地索引：`python scripts/catalog.py --write`
- 跨电脑同步：使用仓默认 `--scope all` 自动包含 `workspace/projects/`，也可单独指定 `--scope projects`。空模板和本地生成的 `INDEX.md` 不参与档案同步。
