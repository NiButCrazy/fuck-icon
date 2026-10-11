# 维护文档与技术细节

> 面向未来维护者（人或 AI）。改代码前先读本文件，改完按「验证清单」跑一遍。
> 原始需求记录在 `README.md`（手动操作流程），本工具是它的自动化实现。

## 1. 项目简介

Windows 11 小工具（tkinter GUI + CLI），两个功能：

1. **替换 VSCode 图标**：把备份图标目录 `E:\备份文件\vsc 图标` 下的全部文件覆盖到
   VSCode 的 win32 资源目录。目标目录从 `Code.VisualElementsManifest.xml` 动态解析，
   覆盖前自动备份原文件，先用 `default.ico` 快速比对决定是否跳过。
2. **替换 .html 文件图标与描述**：自动检测 `.html` 当前由什么软件接管（当前是
   Edge 的 `MSEdgeHTM`），改写注册表里该 ProgId 的 `DefaultIcon` 与默认值（文件描述）。

两个动作写目标位置都需要管理员权限（VSCode 目录 ACL 只给 Users 读权限；HKLM 写入）。

## 2. 运行方式与依赖

```
python main.py        打开 GUI（未提权先弹窗询问，同意后以管理员重启自身）
python main.py all    命令行一键全部替换（自动请求 UAC，完成后在终端回显日志）
```

- 环境：Windows + Python 3.11（本机 `E:\python\python.exe`），tkinter 随 Python 自带。
- Pillow 仅用于图标预览，缺失时预览区域显示提示，其余功能不受影响。
- 核心逻辑（config/errors/applog/winutils/vscode_icons/html_assoc/cli）不依赖任何第三方库。

## 3. 模块结构与职责

核心模块位于 `app/` 包内（包内统一 `from app.xxx import ...` 绝对导入）；项目根目录只放入口 `main.py` 与文档。

| 文件 | 职责 |
| --- | --- |
| `main.py` | 入口：无参数→GUI；有参数→`cli.cli_main`。GUI 启动前处理提权询问与 `sys.excepthook` |
| `app/config.py` | 所有路径与常量（`PROJECT_DIR` 为项目根目录）。改默认值优先来这里 |
| `app/errors.py` | `ActionError`：可预期的操作错误，消息直接展示给用户 |
| `app/applog.py` | 日志初始化（文件 + `log_queue`）。所有模块统一 `from app.applog import log` |
| `app/winutils.py` | `is_admin` / `relaunch_as_admin` / `refresh_icon_cache` |
| `app/vscode_icons.py` | VSCode 替换：清单解析、快速比对、备份、逐文件复制 |
| `app/html_assoc.py` | `.html` 接管检测（ProgId→软件名）与注册表写入 |
| `app/preview.py` | ico/png → PhotoImage 预览（Pillow 可选） |
| `app/gui.py` | tkinter 界面：主页两个动作区 + 日志子页 + 全局异常兜底 |
| `app/cli.py` | 命令行 `all`：提权（PowerShell -Wait）与日志回显 |

运行时生成：`logs\app_YYYYMMDD.log`（UTF-8）、`backup\<时间戳>\win32\`（覆盖前备份）。

## 4. 关键接口约定

两个动作函数与界面完全解耦（GUI/CLI 共用），是修改时的核心边界：

```python
apply_vscode_icons(src_raw: str, vscode_raw: str) -> (level: str, msg: str)
apply_html_icon(ico_raw: str, description: str) -> (level: str, msg: str)
```

- `level`：`"ok"` 正常完成 / `"skip"` 已是最新跳过 / `"warn"` 部分失败。
- 致命的可预期问题（目录不存在、无权限、XML 坏了等）抛 `ActionError`，消息面向用户。
- 未预期异常不在此层捕获，由 GUI/CLI 兜底记 traceback。

调用方映射：GUI 把 `ok/skip/warn` 变成 info/info/warning 弹窗；CLI 打印并决定退出码。

辅助函数：

| 函数 | 返回 |
| --- | --- |
| `resolve_win32_dir(vscode_dir)` | `(win32目录, None)` 或 `(None, 错误消息)` |
| `quick_same(src, target)` | `True` 一致 / `False` 有差异 / `None` 无法判断 |
| `detect_html_handler()` | `(ProgId, 软件名, 来源)`；检测不到时 ProgId 为 `None` |
| `progid_hive(progid)` | `(注册表根, "HKLM"/"HKCU")` |
| `load_icon_photo(path, box)` | PhotoImage；失败抛异常 |

## 5. 核心流程

### 5.1 VSCode 图标替换（vscode_icons.apply_vscode_icons）

1. 校验备份目录存在且非空；校验 VSCode 目录存在。
2. 解析 `Code.VisualElementsManifest.xml` 的 `Square150x150Logo` 属性 → `dirname` → 目标 win32 目录。
3. `samefile` 防呆：备份目录与目标目录相同则拒绝。
4. `quick_same(default.ico)`：一致→返回 skip；文件缺失→警告后继续；有差异→继续。
5. 备份：`copytree(目标, backup/<时间戳>/win32)`；**备份失败即中止**（不覆盖）。
6. 逐个 `copy2`，单文件失败收集起来不中断；全部结束后汇总成功/失败数。
7. `refresh_icon_cache()`，返回 `(warn|ok, 摘要)`。

### 5.2 HTML 图标替换（html_assoc.apply_html_icon）

1. 校验 ico 存在、描述非空。
2. 检测 ProgId：`HKCU\...\FileExts\.html\UserChoice` → 回退 `HKCR\.html` 默认值 → 回退 `MSEdgeHTM`。
3. `progid_hive`：ProgId 在 `HKLM\Software\Classes` 有注册就写 HKLM，否则写 `HKCU\Software\Classes`。
4. 写两个值：`<ProgId>` 默认值 = 文件描述；`<ProgId>\DefaultIcon` 默认值 = `<ico 路径>,0`。
5. `PermissionError` → ActionError「需要管理员权限」。
6. `refresh_icon_cache()`，返回 `(ok, 摘要)`。幂等，可重复执行。

### 5.3 提权

- GUI：`winutils.relaunch_as_admin()` 用 `ShellExecuteW "runas"` 重启自身（优先 pythonw.exe 免控制台窗口），
  原进程退出；用户拒绝/取消则在主界面显示红色警告条降级运行。
- CLI：`cli.cli_main` 用 `powershell Start-Process -Verb RunAs -Wait -PassThru` 等提权实例完成，
  再按日志文件行数差把新增日志回显到当前终端（提权实例跑 pythonw，无窗口无输出）。

## 6. 关键设计决策与坑

1. **目标目录绝不能硬编码**：`E:\Microsoft VS Code\2a59476c9b\...` 中的哈希目录随 VSCode 更新变化，
   必须每次从清单 XML 解析。
2. **default.ico 快速比对是用户明确要求**：一致即认为整套图标已是替换后状态而整体跳过；
   如果有其他文件不一致（如手工改过个别文件）也会被跳过——这是已知取舍，不要"好心"改成全量对比。
3. **不直接改 UserChoice**：`FileExts\.html\UserChoice` 受 Windows Hash 校验保护，程序化篡改会被系统
   拒绝/重置；只改 ProgId 本身（图标与描述都从这里取）。
4. **文件描述写在 ProgId 的默认值上**：资源管理器"类型"列显示的就是它。MSEdgeHTM 没有
   `FriendlyTypeName`，所以默认值生效；若未来接管软件定义了 FriendlyTypeName，需另行处理。
5. **写 HKLM 还是 HKCU 是动态判断的**：跟随 ProgId 的实际注册位置，未来默认程序变化也能适配。
6. **图标缓存刷新是异步的**：`ie4uinit.exe -show` + `SHChangeNotify` 不保证立即生效，
   日志会提示"若图标未立即更新，可重启资源管理器"，不要把它当同步步骤做重试。
7. **编码**：日志文件恒 UTF-8；CLI 启动时强制 `sys.stdout` 为 UTF-8（git-bash 管道下默认 cp936 会乱码）；
   GUI 无此问题。
8. **异常边界两层**：可预期的用 `ActionError`（弹窗/打印原文）；其他异常记完整 traceback 进日志，
   界面只显示摘要。GUI 额外挂了 `report_callback_exception` 和 `sys.excepthook`，避免回调异常被静默吞掉。
9. **日志子页**：`QueueHandler → queue.Queue → root.after(200ms)` 泵进 Text（tkinter 标准线程安全惯用法）；
   显示超过 4000 行裁剪最早的 1000 行，磁盘日志不受影响。
10. **动作同步执行**：文件量小（约 30 个），不引入线程；`_run_action` 期间禁用按钮 + 忙碌光标防重入。
11. **界面文案规范（用户要求）**：不使用 ① ② ★ 之类装饰符号，纯文本；仅 ✔ / ✘ 例外允许。
12. **备份会累积**：`backup\<时间戳>\` 目前不自动清理，磁盘紧张时手动删旧目录。

## 7. 常见维护任务

- **改默认路径/默认描述**：改 `app/config.py`（HTML 默认描述同时影响 GUI 输入框初值和 CLI）。
- **支持更多图标扩展名**（如 .jpeg）：改 `app/config.py` 的 `ICON_SUFFIXES`（列表展示与计数共用）。
- **新增一个替换动作**（例如 .pdf 图标）：
  1. 在 `app/` 下新建模块（参考 `app/html_assoc.py`）导出 `apply_xxx(...) -> (level, msg)`，校验失败抛 `ActionError`；
  2. `app/gui.py`：`_build_main_page` 里照抄一个 LabelFrame 区块，加 `_do_replace_xxx` 弹窗包装；
  3. `app/gui.py`：`_do_replace_all` 的元组里追加一项；
  4. `app/cli.py`：`_cli_do_all` 的元组里追加一项；
  5. 需要新默认路径就加进 `app/config.py`。
- **改预览尺寸**：`app/config.py` 的 `PREVIEW_BOX_VSCODE / PREVIEW_BOX_HTML`。
- **改日志位置/格式**：`app/applog.py`。

## 8. 验证清单（改完必跑）

```bash
cd E:\MyCode\实用脚本\fuck-icon

# 1. 全量编译
python -m py_compile main.py app/cli.py app/config.py app/applog.py app/errors.py app/winutils.py app/vscode_icons.py app/html_assoc.py app/preview.py app/gui.py app/__init__.py

# 2. 无 GUI 逻辑冒烟
python -c "import app.vscode_icons as v; from pathlib import Path; print(v.resolve_win32_dir(Path(r'E:\Microsoft VS Code')))"
python -c "import app.html_assoc as h; print(h.detect_html_handler())"

# 3. CLI 端到端（会弹 UAC，需点"是"；应输出 VSCode 跳过 + HTML 写入，退出码 0）
python main.py all; echo "exit=$?"

# 4. 注册表复核（git-bash 里 /ve 要写成 //ve）
reg query "HKLM\Software\Classes\MSEdgeHTM" //ve
reg query "HKLM\Software\Classes\MSEdgeHTM\DefaultIcon" //ve

# 5. GUI 手工检查
python main.py
```

GUI 检查项：标题无装饰符号；三个路径均显示 ✔；故意输错路径应立刻变 ✘ 并显示原因；
列表选中图标右侧有预览；2 区显示接管软件（Microsoft Edge）；"文件描述"默认 `HTML 文档`；
「一键全部替换」汇总弹窗；日志子页实时刷新、「打开日志文件」可用。

## 9. 已知限制

- VSCode 更新会重置图标 → 重跑 `python main.py all` 即可（快速比对会发现差异自动走完整覆盖）。
- Edge 更新一般不会重置 `HKLM\Software\Classes\MSEdgeHTM` 的改写值；若被重置，同样重跑即可。
- 仅支持 Windows（依赖 winreg / ctypes / ie4uinit）。
- 本目录当前**没有版本控制**，建议 `git init` 后再改动，方便回退。
