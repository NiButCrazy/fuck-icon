"""命令行模式：`python main.py all` / `python main.py config <配置文件>`。

非管理员时通过 PowerShell 7（pwsh）的 Start-Process -Verb RunAs -Wait 提权，
等提权实例完成后，把新增的日志行回显到当前终端（提权实例用 pythonw，无窗口）。
提权实例正常返回任务退出码；UAC 被取消/启动失败时 pwsh 会写 stderr，据此区分。
"""

import os
import subprocess
import sys
from pathlib import Path

from app.applog import LOG_PATH, log
from app.config import (
    DEFAULT_HTML_ICO,
    DEFAULT_ICON_SRC,
    DEFAULT_VSCODE_DIR,
    HTML_TYPE_NAME,
    PROJECT_DIR,
    PS_EXE,
    PS_UTF8_CORE,
)
from app.errors import ActionError
from app.html_assoc import apply_html_icon
from app.resource_patch import apply_resource_config
from app.vscode_icons import apply_vscode_icons
from app.winutils import is_admin


def _log_line_count(path: Path):
    try:
        with path.open("r", encoding="utf-8") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def _read_new_log_lines(path: Path, start: int):
    try:
        with path.open("r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    return [line.rstrip() for line in lines[start:]]


def _print_new_log_lines(path: Path, start: int):
    for line in _read_new_log_lines(path, start):
        print(line)


def _quote_arg(arg: str) -> str:
    if not arg:
        return '""'
    if any(ch.isspace() for ch in arg):
        return f'"{arg}"'
    return arg


def _elevate_and_run(args):
    """以管理员实例执行同一命令，完成后回显新增日志并推断退出码。"""
    print("需要管理员权限，正在请求提权（请在 UAC 弹窗中确认）…")
    start = _log_line_count(LOG_PATH)
    exe = sys.executable
    pyw = Path(exe).with_name("pythonw.exe")
    if pyw.is_file():
        exe = str(pyw)
    script = str(PROJECT_DIR / "main.py")
    joined = " ".join(_quote_arg(a) for a in args)
    prelude = ""
    if Path(PS_UTF8_CORE).is_file():
        prelude = f". '{PS_UTF8_CORE}'; "
    ps = prelude + (
        f"$p = Start-Process -Verb RunAs -Wait -PassThru -FilePath '{exe}' "
        f"-WorkingDirectory '{os.getcwd()}' "
        f"-ArgumentList '\"{script}\" {joined}'; exit $p.ExitCode"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [PS_EXE, "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=900,
            creationflags=flags,
        )
    except Exception as exc:
        print(f"提权执行失败：{exc}")
        return 1
    err = (proc.stderr or "").strip()
    if proc.returncode != 0 and err:
        print("提权被取消或执行失败。")
        print(err[:800])
        return 1
    new_lines = _read_new_log_lines(LOG_PATH, start)
    print("执行完成，管理员实例的日志如下：")
    for line in new_lines:
        print(line)
    return proc.returncode


def _cli_do_all():
    had_fail = False
    for name, fn in (
        ("VSCode 图标", lambda: apply_vscode_icons(DEFAULT_ICON_SRC, DEFAULT_VSCODE_DIR)),
        ("HTML 图标", lambda: apply_html_icon(DEFAULT_HTML_ICO, HTML_TYPE_NAME)),
    ):
        try:
            level, msg = fn()
            tag = "（已跳过）" if level == "skip" else ""
            if level == "warn":
                had_fail = True
            log.info("[%s]%s %s", name, tag, msg)
            print(f"[{name}]{tag}\n{msg}")
        except ActionError as exc:
            had_fail = True
            log.error("[%s] %s", name, exc)
            print(f"[{name}] 失败：{exc}")
        except Exception as exc:
            had_fail = True
            log.exception("[%s] 未预期错误", name)
            print(f"[{name}] 失败：未预期错误 {exc}（详见日志）")
    print("全部完成。" if not had_fail else "完成，但有失败项。")
    return 1 if had_fail else 0


def _cli_apply_config(config_path: str):
    try:
        level, msg = apply_resource_config(config_path)
    except ActionError as exc:
        log.error("[配置] %s", exc)
        print(f"[配置] 失败：{exc}")
        return 1
    except Exception as exc:
        log.exception("[配置] 未预期错误")
        print(f"[配置] 失败：未预期错误 {exc}（详见日志）")
        return 1
    log.info("[配置] %s", msg)
    print(msg)
    return 0 if level == "ok" else 1


def _print_usage():
    print("用法：python main.py all                    一键替换 VSCode 图标 + HTML 图标")
    print("      python main.py config <配置文件>     按配置模板批量替换软件资源（图标/位图等）")
    print("      python main.py                       打开图形界面")
    return 2


def cli_main(args):
    try:
        # git-bash 等管道环境下默认走 cp936 会把中文输出打乱
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    if not args:
        return _print_usage()

    cmd = args[0].strip().lower()
    if cmd == "all":
        return _cli_do_all() if is_admin() else _elevate_and_run(args)
    if cmd == "config":
        if len(args) < 2 or not args[1].strip():
            print("用法：python main.py config <配置文件路径>")
            return 2
        return _cli_apply_config(args[1]) if is_admin() else _elevate_and_run(args)

    return _print_usage()
