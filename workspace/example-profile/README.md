# 个人档案空模板

`workspace/example-profile/` 只存放空模板。个人偏好和记忆保存在 `workspace/profile/`，日常读取、检索、索引和跨电脑同步都使用这个目录。请勿在模板中填写个人资料。

第一次建立个人档案时，在自己的使用仓根目录运行以下命令。

```bash
python scripts/catalog.py --init-profile
```

命令只在 `workspace/profile/` 不存在时复制下列七份文件并生成索引。已有目录会原样保留，包括你删掉的主题。换电脑时先克隆自己的使用仓或下载已有档案，无需重新初始化。

| 模板 | 用途 |
|---|---|
| [通用偏好](PREFERENCES.md) | 各类任务都适用的习惯 |
| [工作协作](preferences/collaboration.md) | 分工、评审与进度沟通 |
| [交付格式](preferences/deliverable-formats.md) | 报告、幻灯片等交付物 |
| [记忆说明](MEMORY.md) | 个人记录的整理与拆分 |
| [背景与经验](memory/background-and-experience.md) | 跨项目背景 |
| [约定与术语](memory/conventions-and-terms.md) | 常用词义与适用范围 |
| [长期目标](memory/long-term-goals.md) | 目标与期限 |

修改真实档案后，用 `python scripts/catalog.py --write` 刷新索引。使用仓的 `all` 和 `profile` 范围都会同步真实档案，模板和生成的索引均不在同步范围内。
