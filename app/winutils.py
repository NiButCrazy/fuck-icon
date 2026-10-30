"""Windows 平台工具：管理员检测 / 提权重启 / 图标缓存刷新。"""

import ctypes
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from app.applog import log
from app.config import BACKUP_ROOT, PROJECT_DIR


def new_backup_stamp():
    """返回 backup/ 下一个不冲突的时间戳目录（尚未创建）。"""
    base = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = BACKUP_ROOT / base
    n = 1
    while candidate.exists():
        candidate = BACKUP_ROOT / f"{base}_{n}"
        n += 1
    return candidate


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """以管理员身份重启本工具（ShellExecuteW runas）。用户同意并启动成功返回 True。

    优先用 pythonw.exe 重启，避免多一个控制台窗口。
    """
    exe = sys.executable
    pyw = Path(exe).with_name("pythonw.exe")
    if pyw.is_file():
        exe = str(pyw)
    script = str(PROJECT_DIR / "main.py")
    try:
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, f'"{script}"', str(PROJECT_DIR), 1
        )
    except Exception as exc:
        log.error("请求提权失败：%s", exc)
        return False
    if ret > 32:
        log.info("已以管理员身份重新启动")
        return True
    log.warning("提权启动失败（返回码 %s）", ret)
    return False


def refresh_icon_cache():
    """刷新资源管理器图标缓存与关联显示。失败只记警告，不影响替换结果。"""
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["ie4uinit.exe", "-show"], check=False, timeout=20, creationflags=flags
        )
        log.info("已请求刷新系统图标缓存")
    except Exception as exc:
        log.warning("刷新图标缓存失败（不影响替换结果）：%s", exc)
    try:
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(
            SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None
        )
    except Exception as exc:
        log.warning("通知资源管理器刷新失败（不影响替换结果）：%s", exc)
