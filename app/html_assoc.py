""".html 关联维护：接管软件检测 + 注册表写入（DefaultIcon 与文件描述）。

写入位置（HKLM / HKCU）由 ProgId 的实际注册位置决定；
绝不直接修改 UserChoice——它受 Windows Hash 校验保护，篡改会被系统重置。
"""

import re
import winreg
from pathlib import Path

from app.applog import log
from app.errors import ActionError
from app.winutils import refresh_icon_cache

WOW64_64 = getattr(winreg, "KEY_WOW64_64KEY", 0)


def resolve_progid_app_name(progid):
    """由 ProgId 推断接管的软件名。

    依次尝试：Application\\ApplicationName → ApplicationIcon/DefaultIcon 的 exe
    → shell\\open\\command 里的 exe → 兜底返回 ProgId 本身。
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{progid}\Application") as key:
            name, _ = winreg.QueryValueEx(key, "ApplicationName")
        if name:
            return name
    except OSError:
        pass
    for sub, val in (
        (rf"{progid}\Application", "ApplicationIcon"),
        (rf"{progid}\DefaultIcon", ""),
    ):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, sub) as key:
                raw, _ = winreg.QueryValueEx(key, val)
            exe = str(raw).rsplit(",", 1)[0].strip().strip('"')
            if exe.lower().endswith(".exe"):
                return Path(exe).stem
        except OSError:
            continue
    try:
        with winreg.OpenKey(
            winreg.HKEY_CLASSES_ROOT, rf"{progid}\shell\open\command"
        ) as key:
            cmd, _ = winreg.QueryValueEx(key, "")
        m = re.search(r'"([^"]+\.exe)"', cmd, re.IGNORECASE) or re.search(
            r"([^\s]+\.exe)", cmd, re.IGNORECASE
        )
        if m:
            return Path(m.group(1)).stem
    except OSError:
        pass
    return progid


def detect_html_handler():
    """检测 .html 当前由什么软件接管。

    读取顺序：UserChoice（用户默认应用）→ HKCR\\.html 默认值（系统关联）。
    返回 (ProgId, 软件名, 来源描述)；未检测到时 ProgId 为 None。
    """
    progid, source = None, ""
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.html\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            progid, _ = winreg.QueryValueEx(key, "ProgId")
        source = "用户默认应用"
    except OSError:
        progid = None
    if not progid:
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ".html") as key:
                progid, _ = winreg.QueryValueEx(key, "")
            source = "系统关联"
        except OSError:
            progid = None
    if not progid:
        return None, "未检测到", "无 .html 关联"
    return progid, resolve_progid_app_name(progid), source


def progid_hive(progid):
    """ProgId 注册在 HKLM 则返回 (HKLM, "HKLM")，否则退回 HKCU（用户级覆盖）。"""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            rf"Software\Classes\{progid}",
            0,
            winreg.KEY_READ | WOW64_64,
        ):
            return winreg.HKEY_LOCAL_MACHINE, "HKLM"
    except OSError:
        return winreg.HKEY_CURRENT_USER, "HKCU"


def apply_html_icon(ico_raw: str, description: str):
    """替换 .html 图标与文件描述。返回 (level, 消息)；致命问题抛 ActionError。

    文件描述写在 ProgId 键的默认值上（资源管理器"类型"列显示的就是它）。
    """
    ico_raw = (ico_raw or "").strip()
    if not ico_raw:
        raise ActionError("目标图标文件为空，请先选择。")
    ico = Path(ico_raw)
    if not ico.is_file():
        raise ActionError(f"图标文件不存在：{ico}")
    description = (description or "").strip()
    if not description:
        raise ActionError("文件描述不能为空。")

    progid, _, _ = detect_html_handler()
    if not progid:
        log.warning("未能确定 .html 的 ProgId，回退使用 MSEdgeHTM")
        progid = "MSEdgeHTM"
    hive, hive_name = progid_hive(progid)
    log.info("HTML 关联 ProgId：%s，写入位置：%s", progid, hive_name)

    access = winreg.KEY_SET_VALUE | WOW64_64
    try:
        with winreg.CreateKeyEx(hive, rf"Software\Classes\{progid}", 0, access) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, description)
        with winreg.CreateKeyEx(
            hive, rf"Software\Classes\{progid}\DefaultIcon", 0, access
        ) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f"{ico},0")
    except PermissionError:
        raise ActionError("写入注册表被拒绝：需要管理员权限，请以管理员身份重新运行本程序。")
    except OSError as exc:
        raise ActionError(f"写入注册表失败：{exc}")

    log.info("已设置文件描述为「%s」，图标为 %s", description, ico)
    refresh_icon_cache()
    return "ok", (
        f"已将 .html 文件（{progid}）的描述改为「{description}」，\n"
        f"图标改为：\n{ico}\n\n若图标未立即更新，可重启资源管理器。"
    )
