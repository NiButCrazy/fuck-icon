# fuck-icon 图标替换工具

Windows 小工具：替换 VSCode 图标、.html 文件图标与描述（注册表）、按 JSON 配置模板批量替换
exe/dll 内嵌资源（图标/位图等，调用改名的 Resource Hacker）。GUI + CLI，需要管理员权限。

- 改代码前先读 [MAINTENANCE.md](MAINTENANCE.md)（模块结构、接口约定、设计决策、验证清单都在里面）
- 结构：核心模块在 `app/` 包内（包内统一 `from app.xxx import ...`），根目录只放入口 main.py 与文档
- 入口：`python main.py`（GUI）/ `python main.py all`（VSCode+HTML 全量替换，自动提权）/
  `python main.py config <配置文件>`（按配置模板替换软件资源，自动提权）
- 资源替换配置：`configs/*.json`，schema 见 MAINTENANCE 5.3 与 `configs/example.json`；
  引擎为 `E:\Misc\小程序合集\图标杀手.exe`（Resource Hacker 5.2.8，路径在 `app/config.py` 的 `RESHACK_PATH`）
- 配置支持三类任务：资源任务（type/name/source，或用 sources 键值对批量写多组资源）、
  简单任务（只需 dist+source，type=file/dir 可省略自动判断）、文本任务（type=text + dist + replacements 键值对）
- GUI 3 区列表是持久化白名单（`configs/whitelist.json`）；「一键执行白名单全部」只跑白名单，
  手动执行不受白名单限制（用户要求）
- CLI 提权统一用 `pwsh`（PowerShell 7），不要改回 `powershell.exe`
- 原始需求记录：[README.md](README.md)
- 界面文案规范：不用 ① ★ 等装饰符号，仅 ✔/✘ 允许；箭头 ← → 可用
- 依赖：核心仅标准库 + tkinter；Pillow 仅用于图标预览（可缺失）
