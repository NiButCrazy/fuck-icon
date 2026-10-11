# fuck-icon 图标替换工具

Windows 小工具：替换 VSCode 图标、.html 文件图标与描述（注册表）。GUI + CLI，需要管理员权限。

- 改代码前先读 [MAINTENANCE.md](MAINTENANCE.md)（模块结构、接口约定、设计决策、验证清单都在里面）
- 结构：核心模块在 `app/` 包内（包内统一 `from app.xxx import ...`），根目录只放入口 main.py 与文档
- 入口：`python main.py`（GUI）/ `python main.py all`（CLI 全量替换，自动提权）
- 原始需求记录：[README.md](README.md)
- 界面文案规范：不用 ① ★ 等装饰符号，仅 ✔/✘ 允许；箭头 ← → 可用
- 依赖：仅标准库 + tkinter；Pillow 仅用于图标预览（可缺失）
