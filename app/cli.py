"""命令行模式：`python main.py all` 一键全量替换。

非管理员时通过 PowerShell Start-Process -Verb RunAs -Wait 提权，
等提权实例完成后，把新增的日志行回显到当前终端（提权实例用 pythonw，无窗口）。
"""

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
)
from app.errors import ActionError
from app.html_assoc import apply_html_icon
from app.vscode_icons import apply_vscode_icons
from app.winutils import is_admin


def _log_line_count(path: Path):
    try:
        with path.open("r", encoding="utf-8") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def _print_new_log_lines(path: Path, start: int):
    try:
        with path.open("r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return
    for line in lines[start:]:
        print(line.rstrip())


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


def cli_main(args):
    try:
        # git-bash 等管道环境下默认走 cp936 会把中文输出打乱
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    cmd = args[0].strip().lower()
    if cmd == "all":
        if is_admin():
            return _cli_do_all()
        print("需要管理员权限，正在请求提权（请在 UAC 弹窗中确认）…")
        start = _log_line_count(LOG_PATH)
        exe = sys.executable
        pyw = Path(exe).with_name("pythonw.exe")
        if pyw.is_file():
            exe = str(pyw)
        script = str(PROJECT_DIR / "main.py")
        ps = (
            f"$p = Start-Process -Verb RunAs -Wait -PassThru -FilePath '{exe}' "
            f"-ArgumentList '\"{script}\" all'; exit $p.ExitCode"
        )
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=600,
                creationflags=flags,
            )
        except Exception as exc:
            print(f"提权执行失败：{exc}")
            return 1
        if proc.returncode != 0:
            print("提权被取消或执行失败。")
            err = (proc.stderr or "").strip()
            if err:
                print(err[:800])
            return 1
        print("替换完成，管理员实例的日志如下：")
        _print_new_log_lines(LOG_PATH, start)
        return 0
    print("用法：python main.py all    以管理员权限一键替换全部图标")
    print("      python main.py        打开图形界面")
    return 2
