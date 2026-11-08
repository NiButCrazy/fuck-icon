# 维护文档与技术细节

> 面向未来维护者（人或 AI）。改代码前先读本文件，改完按「验证清单」跑一遍。
> 原始需求记录在 `README.md`（手动操作流程），本工具是它的自动化实现。

## 1. 项目简介

Windows 11 小工具（tkinter GUI + CLI），三个功能：

1. **替换 VSCode 图标**：把备份图标目录 `E:\备份文件\vsc 图标` 下的全部文件覆盖到
   VSCode 的 win32 资源目录。目标目录从 `Code.VisualElementsManifest.xml` 动态解析，
   覆盖前自动备份原文件，先用 `default.ico` 快速比对决定是否跳过。
2. **替换 .html 文件图标与描述**：自动检测 `.html` 当前由什么软件接管（当前是
   Edge 的 `MSEdgeHTM`），改写注册表里该 ProgId 的 `DefaultIcon` 与默认值（文件描述）。
3. **自定义资源替换 + 简单文件图标替换（配置模板）**：读取 `configs/*.json`。
   资源任务调用外部的「图标杀手.exe」（Resource Hacker 5.2.8）批量替换 exe/dll 内嵌资源
   （图标组 ICONGROUP、位图 BITMAP 等）；简单任务只需 `dist` + `source`，支持单文件覆盖
   （type=file）和整目录图标覆盖（type=dir）；文本任务（type=text）按键值对替换文本文件中的
   字符串，保持原编码与 BOM。每个目标先备份，写入后尽量回读校验。

三个动作写目标位置都需要管理员权限（VSCode 目录 ACL 只给 Users 读权限；HKLM 写入；
Program Files 下的软件文件）。

## 2. 运行方式与依赖

```
python main.py                       打开 GUI（未提权先弹窗询问，同意后以管理员重启自身）
python main.py all                   命令行一键全部替换（VSCode + HTML，自动请求 UAC）
python main.py config <配置文件>     按 JSON 配置模板批量替换软件资源（自动请求 UAC）
```

- 环境：Windows + Python 3.11（本机 `E:\python\python.exe`），tkinter 随 Python 自带。
- Pillow 仅用于图标预览，缺失时预览区域显示提示，其余功能不受影响。
- 核心逻辑（config/errors/applog/winutils/vscode_icons/html_assoc/resource_patch/cli）不依赖第三方库。
- 资源替换依赖外部 `E:\Misc\小程序合集\图标杀手.exe`（Resource Hacker 5.2.8），路径在
  `app/config.py` 的 `RESHACK_PATH`。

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
| `app/resource_patch.py` | 配置驱动资源替换 + 简单文件/目录覆盖 + 文本字符串替换：JSON 校验、备份、调用 Resource Hacker CLI、日志解析、回读校验 |
| `app/preview.py` | ico/png → PhotoImage 预览（Pillow 可选） |
| `app/gui.py` | tkinter 界面：主页三个动作区（配置区为持久化白名单：添加/移出、多选、一键执行白名单全部）+ 日志子页 + 全局异常兜底 |
| `app/cli.py` | 命令行 `all` / `config`：提权（PowerShell -Wait）与日志回显 |

运行时生成：`logs\app_YYYYMMDD.log`（UTF-8）、`backup\<时间戳>\win32\`（VSCode 覆盖前备份）、
`backup\<时间戳>\resources\`（资源替换前备份）、`files\` / `dirs\`（简单文件/目录覆盖前备份）、
`text\`（文本替换前备份）。示例配置：`configs\example.json`、`configs\example-file-dir.json`、
`configs\example-text.json`。白名单：`configs\whitelist.json`（JSON 字符串数组，相对 configs 目录
或绝对路径；决定「一键执行白名单全部」跑哪些配置）。

## 4. 关键接口约定

两个动作函数与界面完全解耦（GUI/CLI 共用），是修改时的核心边界：

```python
apply_vscode_icons(src_raw: str, vscode_raw: str) -> (level: str, msg: str)
apply_html_icon(ico_raw: str, description: str) -> (level: str, msg: str)
apply_resource_config(config_path: str) -> (level: str, msg: str)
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
| `list_configs()` | `configs/*.json` 路径列表 |
| `load_resource_config(path)` | 归一化的配置 dict；配置级错误抛 `ActionError` |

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

### 5.3 自定义资源替换 / 简单文件图标替换（resource_patch.apply_resource_config）

配置文件 schema 详见模块 docstring 与 `configs/example.json`、`configs/example-file-dir.json`。
任务分两类：

- **资源任务**（`kind=resource`）：`target`（或 `dist`）+ `type` + `name` + `source` 必填，
  `action` 限定 `addoverwrite/addskip/add/modify`。同一应用多组资源可改用
  `sources` 键值对批量写：`"sources": {"1": "a.ico", "MAINICON": "b.ico"}`，
  与 `name/source` 互斥，内部展开为多条任务按顺序执行。
- **简单任务**（`kind=file/dir`）：只需 `dist` + `source`；`type` 写 `file`/`dir`，
  省略时按 dist 自动判断（dist 必须已存在；PE 文件会被拒绝并提示改用资源类型）。
- **文本任务**（`kind=text`）：`dist` + `replacements`（原字符串 → 新字符串）必填；
  字面量顺序替换（非正则、区分大小写），保留原编码与 BOM，先备份再原子替换。

执行流程：

1. `load_resource_config` 校验以上字段；`enabled: false` 可禁用单条；
   相对路径以配置文件目录为基准，支持 `%VAR%` 与 `~`。
2. 简单任务按配置顺序执行：file 先备份再 `copy2` 覆盖并回读 MD5；dir 先 `copytree`
   备份目标目录，再把源目录顶层文件逐个覆盖进目标目录（不递归、不删除目标多余文件、
   忽略子目录并提示个数）。
3. 文本任务按配置顺序执行：解码（BOM → UTF-8 → GB18030）→ 顺序字面量替换 →
   未命中任何字符串则不写文件（警告）→ 备份到 `backup/<时间戳>/text/` →
   临时文件 + `os.replace` 原子替换 → 回读内容比对。
4. 资源任务按 target 分组。目标必须存在且是 PE 文件（MZ 头），否则该目标全部任务失败。
5. 每个目标先备份到 `backup/<时间戳>/resources/<序号>_<文件名>`；备份失败（被占用/无权限）
   则该目标全部任务失败并跳过。
6. 同一目标的**所有资源命令写入一个 UTF-16 脚本，只调用一次**：
   `图标杀手.exe -script <临时脚本>`。脚本的 `[FILENAMES]` 指定 Exe/SaveAs/Log，
   `[COMMANDS]` 逐条写 `-addoverwrite "<source>", TYPE,NAME,LANG`。
   因此每个目标只打开/保存一次，不会按任务反复重写 exe。
7. 解析 UTF-16 日志：没有「成功!」→ 该目标整批失败（只读/被占用等）；出现「错误/失败/error」时，
   日志里没有对应「修改:/添加:」行的任务记失败；有对应行但 addskip 因资源已存在而跳过、
   或 modify 目标不存在时，记警告。
8. 回读校验：ICON/ICONGROUP/BITMAP/PNG 会提取目标资源与源文件比对 MD5；不一致或提取失败记警告。
9. 全部完成后刷新图标缓存，返回 `(ok|warn, 汇总)`；配置级问题抛 `ActionError`。

GUI 的 3 区列表是**持久化白名单**（`configs/whitelist.json`，JSON 字符串数组）：

- 列表只显示白名单条目；「添加配置…」从文件对话框选入（可多选），「移出白名单」移除所选，
  两者都会原子保存白名单文件；缺失条目忽略并记日志，文件损坏时弹错误框。
- 「一键执行白名单全部」只执行白名单中的配置（多于 1 个先确认，完成后汇总）；
  「执行所选配置」和手动输入路径**不受白名单限制**（用户明确要求）。
- 列表支持 Ctrl/Shift 多选，多选时预览显示各配置任务数汇总。

### 5.4 提权

- GUI：`winutils.relaunch_as_admin()` 用 `ShellExecuteW "runas"` 重启自身（优先 pythonw.exe 免控制台窗口），
  原进程退出；用户拒绝/取消则在主界面显示红色警告条降级运行。
- CLI：`cli.cli_main` 用 PowerShell 7（`pwsh`，`-NoProfile` 且存在时预加载
  `C:\Users\Administrator\bin\ai-cli-utf8-core.ps1`）的 `Start-Process -Verb RunAs -Wait -PassThru`
  等提权实例完成，再按日志文件行数差把新增日志回显到当前终端（提权实例跑 pythonw，无窗口无输出）。
  不要改回 `powershell.exe`（Windows PowerShell 5.1）。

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
13. **「图标杀手.exe」是改名的 Resource Hacker 5.2.8**：CLI 即使失败也返回 0，必须以
    UTF-16LE 日志内容判定成败；日志没有「修改:/添加:」行时说明实际未生效。
14. **CLI 支持就地保存**（`-open` 与 `-save` 同一文件），但必须先备份；目标被占用或只读时
    日志无「成功!」标记（可能也没有错误行）。
15. **action 语义有坑**：`modify` 对不存在的资源静默无操作；`addskip` 对已存在的资源跳过；
    二者日志都会出现「成功!」。因此判定成功必须同时看到「修改:」或「添加:」。
16. **改 exe/dll 资源会使数字签名失效**，可能触发软件自校验/反作弊/更新器还原；
    本工具只负责备份和提示，不处理签名问题。
17. **简单 file/dir 任务有安全边界**：file 的目标/源禁止是 exe/dll（防止误把图标写进程序文件）；
    dir 覆盖不递归、不删除目标多余文件；省略 type 时只有 dist 已存在才推断，避免猜错。
18. **覆盖文件/目录也会先备份**：file → `backup/<ts>/files/`，dir → `backup/<ts>/dirs/`。
19. **备份时间戳目录可能冲突**（同一秒连跑两次）：`winutils.new_backup_stamp()` 重名时追加 `_1`、`_2`。
20. **窗口尺寸**（用户要求）：保留初始 `geometry("880x880")` 与 `minsize(780, 720)`，
    同时界面构建完成后按主页内容 `winfo_reqwidth()/reqheight()` 再定型一次
    （避免大窗口留白，实际生效尺寸受 minsize 下限约束）；切换日志页时窗口不跳动。
21. **同一目标的多条资源命令用 `-script` 一次执行**（用户反馈：不要分批生成多个 exe）：
    脚本用 UTF-16LE 编码（支持中文/空格路径，路径加引号）；日志按「修改:/添加:」行
    匹配每个任务，全部命令完成后仍逐条回读校验。日志没有「成功!」时整批按失败处理
    （典型：目标只读、被占用）。不要改回“每条任务一次 -open/-save”的写法。
22. **文本替换保持编码与原子写入**：`_decode_text_bytes` 按 BOM → UTF-8 → GB18030 依次识别，
    写回同一 codec + BOM；临时文件 + `os.replace` 原子替换；未命中任何字符串时不写文件。
    只做字面量顺序替换（非正则），`replacements` 的键必须非空、原/新值不能相同。
23. **配置预览是纯文本 + Tk tag 高亮**：`ScrolledText` 用 tag 给资源类型（蓝粗）、action（橙）、
    序号（紫）、描述（灰）、资源名（洋红）、替换来源（青绿）、顶部描述/多选摘要（深蓝粗）、
    ✔/✘（绿/红）上色，配置错误时整段标红。不是富文本控件，不要为此引入第三方依赖；
    新增高亮类别时在 `_set_config_preview` 的 patterns 里加正则即可（带捕获组时只标组内容）。
24. **执行结果用自定义 ResultDialog 区分强调色**（用户要求）：成功绿色 ✔、警告琥珀色 !、
    失败红色 ✘，顶部色条/标题同色，正文可复制；正文 Text 也用 tag 高亮：`[成功]/[警告]/[失败]`
    行浅色底 + 关键字色，`配置「…」`/`【…】` 深蓝，`原文件备份：…` 青绿，`详情见日志页面` 灰，
    大于 0 的「成功/警告/失败 N」按状态着色。所有带高亮的 Text（结果框、配置预览、日志）
    统一把 `sel` tag 设为蓝底白字并 `tag_raise` 到最高优先级，避免选中文字与高亮色冲突
    （注意：预览的 header tag 只能在构建时 raise 一次，运行期不要再 raise，否则会压过 sel）。
    确认框和普通提示仍用系统 messagebox（系统对话框不支持自定义颜色）。
25. **结果框首帧卡顿的处理**（用户反馈）：`ResultDialog` 构建期间 `withdraw()`，布局/居中完成后
    再 `deiconify()`，避免空白/半成品闪烁；App 启动约 300ms 后用 `show=False` 隐藏预热一次
    （Toplevel/字体/Text tag），首次真正弹出约 10ms（未预热约 150ms）；`main.py` 把 GUI/PIL 等
    重模块延迟到提权询问之后再导入，首个提示出现更快。改动时不要把这些改回同步构建/顶层导入。
26. **VSCode 图标预览默认折叠**（用户要求）：`preview_row` 用 `grid_remove()/grid()` 切换
    （保留布局参数），按钮文案在「展开图标预览 / 收起图标预览」间切换，默认收起以给 3 区腾空间；
    3 区改为 `pack(fill="both", expand=True)`，且 `lf3.rowconfigure(1, weight=1)` +
    `config_row sticky="nsew"`，配置列表/预览随剩余高度伸缩。
27. **主要操作按钮使用强调色**（用户要求）：替换类蓝色 `#005cc5`，执行类绿色 `#2e7d32` /
    `#1b5e20`；ttk 的 Windows 主题会忽略背景色，所以这些按钮用 `tk.Button`（`accent_button`）。
    `_run_action` 的禁用逻辑必须同时兼容 ttk.Button（`.state`）与 tk.Button（`.configure state`）。
    「展开图标预览」固定在最左侧，不着色。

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
- **新增/修改资源替换配置**：在 `configs/` 放 UTF-8 JSON（schema 见
  `app/resource_patch.py` 模块 docstring 与 `configs/example.json`），不需要改代码；
  简单文件/目录任务见 `configs/example-file-dir.json`，语义在 `_apply_copy_task`；
  文本任务见 `configs/example-text.json`，语义在 `_apply_text_task`。
- **换 Resource Hacker 路径**：`app/config.py` 的 `RESHACK_PATH`。
- **支持新的「可回读校验」资源类型**：在 `app/resource_patch.py` 的 `VERIFY_EXTS` 加扩展名映射。
- **允许新的 RH 动作**：`SUPPORTED_ACTIONS`，同时检查第 5.3 节的日志判定逻辑。

## 8. 验证清单（改完必跑）

```bash
cd E:\MyCode\Scripts\fuck-icon

# 1. 全量编译
python -m py_compile main.py app/cli.py app/config.py app/applog.py app/errors.py app/winutils.py app/vscode_icons.py app/html_assoc.py app/resource_patch.py app/preview.py app/gui.py app/__init__.py

# 2. 无 GUI 逻辑冒烟
python -c "import app.vscode_icons as v; from pathlib import Path; print(v.resolve_win32_dir(Path(r'E:\Microsoft VS Code')))"
python -c "import app.html_assoc as h; print(h.detect_html_handler())"
python -c "from app.resource_patch import load_resource_config; print(load_resource_config(r'configs/example.json')['name'])"
python -c "from app.resource_patch import load_resource_config; print(load_resource_config(r'configs/example-file-dir.json')['name'])"
python -c "from app.resource_patch import load_resource_config; print(load_resource_config(r'configs/example-text.json')['name'])"

# 3. 示例配置执行（目标不存在时应给出失败汇总而不是崩溃；真正替换用你自己的配置）
python main.py config configs/example.json; echo "exit=$?"
python main.py config configs/example-file-dir.json; echo "exit=$?"

# 4. CLI 端到端（会弹 UAC，需点"是"；应输出 VSCode 跳过 + HTML 写入，退出码 0）
python main.py all; echo "exit=$?"

# 5. 注册表复核（git-bash 里 /ve 要写成 //ve）
reg query "HKLM\Software\Classes\MSEdgeHTM" //ve
reg query "HKLM\Software\Classes\MSEdgeHTM\DefaultIcon" //ve

# 6. GUI 手工检查
python main.py
```

GUI 检查项：标题无装饰符号；三个路径均显示 ✔；故意输错路径应立刻变 ✘ 并显示原因；
VSCode 图标预览默认折叠，「展开图标预览」在最左侧，可显示列表/预览、「收起图标预览」恢复，
3 区高度随之伸缩；替换类按钮为蓝色强调、执行类为绿色强调；2 区显示接管软件（Microsoft Edge）；
"文件描述"默认 `HTML 文档`；
3 区列表只显示白名单（`configs/whitelist.json`，默认含 bandizip.json、idm.json），可多选；
「添加配置…」「移出白名单」能持久化到该文件；「一键执行白名单全部」只跑白名单，多于 1 个先确认、
完成后汇总；手动输入/浏览的配置不受白名单限制；「一键全部替换」汇总弹窗；
执行结果对话框按成功（绿 ✔）/警告（琥珀 !）/失败（红 ✘）显示强调色，并可「复制内容」；
日志子页实时刷新、「打开日志文件」可用。

资源替换的真实回归（沙盒，不弹 UAC）：复制一个 exe 和 ico 到临时目录，写一份临时配置，
直接调用 `apply_resource_config`，确认汇总里出现「回读校验一致」且 `backup/<时间戳>/resources`
有备份文件即可（测试后清理临时目录和备份）。

## 9. 已知限制

- VSCode 更新会重置图标 → 重跑 `python main.py all` 即可（快速比对会发现差异自动走完整覆盖）。
- Edge 更新一般不会重置 `HKLM\Software\Classes\MSEdgeHTM` 的改写值；若被重置，同样重跑即可。
- 资源替换只对 exe/dll 内嵌资源有效，不支持 UWP 包、快捷方式图标或外部图标文件；
  修改会令数字签名失效；软件运行中无法写入；软件更新可能恢复原图标，需要重跑配置。
- 简单 dir 覆盖只处理源目录顶层文件，不递归、不删除目标目录多余文件；完成同样会刷新图标缓存。
- text 任务只支持单文件的字面量替换（非正则）；新字符串必须能用原编码表示
  （例如 GB18030 文件不能写入 emoji），否则该任务报编码错误且不写文件。
- 仅支持 Windows（依赖 winreg / ctypes / ie4uinit）。
- 本目录虽有 Git 仓库，但历史上曾处于无版本控制状态；改动前先确认当前状态，方便回退。
