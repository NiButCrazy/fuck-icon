"""VSCode 图标替换：目标目录解析 → default.ico 快速比对 → 备份 → 覆盖。

入口 apply_vscode_icons 与 GUI/CLI 完全解耦，只接收字符串路径参数。
约定：正常返回 (level, 消息)，level 为 "ok" / "skip" / "warn"；
致命的可预期问题抛 ActionError。
"""

import filecmp
import ntpath
import os
import shutil
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from app.applog import log
from app.config import BACKUP_ROOT, MANIFEST_NAME, QUICK_CHECK_FILE
from app.errors import ActionError
from app.winutils import refresh_icon_cache


def resolve_win32_dir(vscode_dir: Path):
    """解析清单 XML，返回 (win32 目录, None) 或 (None, 错误消息)。

    清单中的路径形如 "2a59476c9b\\resources\\app\\resources\\win32\\code_150x150.png"，
    相对 VSCode 安装目录；哈希目录名随 VSCode 更新变化，绝不能硬编码。
    """
    manifest = vscode_dir / MANIFEST_NAME
    if not manifest.is_file():
        return None, f"未找到清单文件：{manifest}"
    try:
        root = ET.parse(manifest).getroot()
    except ET.ParseError as exc:
        return None, f"清单 XML 解析失败：{exc}"
    except OSError as exc:
        return None, f"读取清单失败：{exc}"
    node = next(
        (el for el in root.iter() if el.tag.split("}")[-1] == "VisualElements"), None
    )
    if node is None:
        return None, "清单中缺少 VisualElements 节点"
    rel = node.get("Square150x150Logo")
    if not rel:
        return None, "清单中缺少 Square150x150Logo 属性"
    rel_dir = ntpath.dirname(rel)
    if not rel_dir:
        return None, f"清单中图标路径异常：{rel}"
    target = vscode_dir / Path(rel_dir)
    if not target.is_dir():
        return None, f"清单指向的目录不存在：{target}"
    return target, None


def quick_same(src: Path, target: Path):
    """用 default.ico 快速判断是否已替换过（用户要求的省时对比方案）。

    返回 True(一致) / False(不一致) / None(无法判断)。
    一致即认为整套图标已是替换后状态，可以跳过整个覆盖流程。
    """
    s = src / QUICK_CHECK_FILE
    t = target / QUICK_CHECK_FILE
    if not s.is_file() or not t.is_file():
        return None
    try:
        return filecmp.cmp(s, t, shallow=False)
    except OSError as exc:
        log.warning("快速比对 %s 失败：%s", QUICK_CHECK_FILE, exc)
        return None


def apply_vscode_icons(src_raw: str, vscode_raw: str):
    """替换 VSCode 图标。返回 (level, 消息)；致命问题抛 ActionError。"""
    src_raw = (src_raw or "").strip()
    if not src_raw:
        raise ActionError("备份图标目录为空，请先选择。")
    src = Path(src_raw)
    if not src.is_dir():
        raise ActionError(f"备份图标目录不存在：{src}")
    files = [p for p in sorted(src.iterdir()) if p.is_file()]
    if not files:
        raise ActionError(f"备份图标目录中没有文件：{src}")

    vscode_raw = (vscode_raw or "").strip()
    if not vscode_raw:
        raise ActionError("VS Code 目录为空，请先选择。")
    vscode_dir = Path(vscode_raw)
    if not vscode_dir.is_dir():
        raise ActionError(f"VS Code 目录不存在：{vscode_dir}")
    target, err = resolve_win32_dir(vscode_dir)
    if target is None:
        raise ActionError(f"无法定位目标图标目录：{err}")

    try:
        same_dir = os.path.samefile(src, target)
    except OSError:
        same_dir = False
    if same_dir:
        raise ActionError("备份目录与目标目录相同，拒绝执行。")

    log.info("开始替换 VSCode 图标：%s -> %s", src, target)
    matched = quick_same(src, target)
    if matched is True:
        log.info("快速比对 %s：目标图标已是替换后状态，跳过覆盖。", QUICK_CHECK_FILE)
        return "skip", f"目标目录的 {QUICK_CHECK_FILE} 与备份一致，图标已是替换后的状态，本次跳过覆盖。"
    if matched is None:
        log.warning("快速比对不可用（%s 缺失），将执行完整替换。", QUICK_CHECK_FILE)
    else:
        log.info("快速比对 %s：存在差异，开始覆盖。", QUICK_CHECK_FILE)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = BACKUP_ROOT / stamp / target.name
    try:
        shutil.copytree(target, backup_dir)
    except OSError as exc:
        raise ActionError(f"备份原图标失败，已中止覆盖：{exc}")
    log.info("原图标已备份到 %s", backup_dir)

    ok, fails = 0, []
    for f in files:
        try:
            shutil.copy2(f, target / f.name)
            ok += 1
        except OSError as exc:
            fails.append(f"{f.name}: {exc}")
            log.error("复制失败 %s -> %s：%s", f.name, target, exc)
    log.info("VSCode 图标替换完成：成功 %d 个，失败 %d 个", ok, len(fails))
    refresh_icon_cache()

    if fails:
        detail = "\n".join(fails[:10])
        return "warn", (
            f"成功 {ok} 个，失败 {len(fails)} 个：\n{detail}\n\n"
            f"原图标备份：{backup_dir}\n完整信息见日志页面。"
        )
    return "ok", (
        f"已替换 {ok} 个图标文件。\n\n原图标备份：{backup_dir}\n\n"
        "若图标未立即更新，可重启资源管理器。"
    )
