"""自定义资源替换 + 简单文件图标替换（配置模板驱动）。

资源替换调用 Resource Hacker 5.x CLI；简单文件/目录覆盖由 Python 直接完成。
配置文件为 UTF-8 JSON（示例见 configs/example.json、configs/example-file-dir.json）。

完整资源任务（需要 type/name）：
{
  "target": "目标 exe/dll（也可写 dist）",
  "type": "ICONGROUP / BITMAP / PNG ...",
  "name": "资源名/ID，如 1 / MAINICON / CHECKBOX16",
  "source": "替换用文件",
  "action": "addoverwrite | addskip | add | modify（默认 addoverwrite）",
  "lang": "语言 ID，留空表示任意"
}

同一应用多组资源可用键值对批量写（sources 与 name/source 互斥，仅资源任务支持）：
{
  "target": "目标 exe/dll",
  "type": "ICONGROUP",
  "sources": { "1": "icons\\a.ico", "2": "icons\\b.ico", "MAINICON": "icons\\main.ico" }
}
同一目标的多条资源命令会写入一个 RH 脚本一次执行，只保存一次目标文件。

简单文件图标任务（只需要 dist + source；type 可写 file/dir，省略时按 dist 自动判断）：
{
  "dist": "目标文件或目标目录",
  "source": "源文件或源目录",
  "type": "file | dir"
}
- file：用 source 覆盖 dist（先备份，覆盖后 MD5 校验）；dist 不能是 exe/dll。
- dir：把 source 目录里的文件整体覆盖到 dist 目录（不递归、不删除目标多余文件），
  覆盖前备份整个 dist 目录。

文本字符串替换任务（type=text）：
{
  "dist": "目标文本文件",
  "type": "text",
  "replacements": { "原字符串": "新字符串", "another": "replacement" }
}
- 字面量顺序替换（非正则，区分大小写）；保留原编码（UTF-8/UTF-16/UTF-32/GB18030）与 BOM；
  先备份到 backup/<ts>/text/，临时文件原子替换后回读校验。

通用字段：name/description；defaults.action / defaults.lang；enabled=false 可禁用单条。
相对路径以配置文件所在目录为基准，支持 %VAR% 和 ~。

约定：正常返回 (level, msg)，level 为 ok / warn；配置级问题抛 ActionError。
所有被覆盖的文件先备份到 backup/<时间戳>/（resources / files / dirs 子目录）。
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.applog import log
from app.config import CONFIGS_DIR, RESHACK_PATH
from app.errors import ActionError
from app.winutils import new_backup_stamp, refresh_icon_cache

SUPPORTED_ACTIONS = {"addoverwrite", "addskip", "add", "modify"}
VERIFY_EXTS = {"ICON": ".ico", "ICONGROUP": ".ico", "BITMAP": ".bmp", "PNG": ".png"}
RH_TIMEOUT = 120
COPY_TYPE_NAMES = {"FILE": "file", "DIR": "dir"}
TEXT_TYPE_NAMES = {"TEXT": "text"}
PE_SUFFIXES = {".exe", ".dll", ".sys", ".ocx", ".cpl", ".scr"}


def list_configs():
    """返回 configs 目录下的所有 JSON 配置（按文件名排序）。"""
    if not CONFIGS_DIR.is_dir():
        return []
    return sorted(CONFIGS_DIR.glob("*.json"))


def _resolve_path(raw, base: Path) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(str(raw).strip())))
    if not p.is_absolute():
        p = base / p
    return p


def _normalize_type(raw) -> str:
    rtype = str(raw).strip().upper()
    if rtype.startswith("RT_"):
        rtype = rtype[3:]
    return rtype


def load_resource_config(config_path: str):
    """读取并校验配置，返回归一化后的 dict；配置级问题抛 ActionError。"""
    if not (config_path or "").strip():
        raise ActionError("未选择配置文件。")
    path = Path(os.path.expandvars(os.path.expanduser(config_path.strip())))
    if not path.is_file():
        raise ActionError(f"配置文件不存在：{path}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ActionError(f"配置文件 JSON 解析失败（第 {exc.lineno} 行）：{exc.msg}")
    except OSError as exc:
        raise ActionError(f"读取配置文件失败：{exc}")

    if not isinstance(raw, dict):
        raise ActionError("配置文件顶层必须是 JSON 对象。")
    tasks_raw = raw.get("tasks")
    if not isinstance(tasks_raw, list) or not tasks_raw:
        raise ActionError("配置中缺少非空的 tasks 数组。")

    base = path.parent
    defaults = raw.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ActionError("defaults 必须是对象。")
    default_action = str(defaults.get("action", "addoverwrite")).strip().lower()
    default_lang = str(defaults.get("lang", "")).strip()

    tasks, errors = [], []
    seq = 0
    for idx, item in enumerate(tasks_raw, 1):
        prefix = f"第 {idx} 个任务"
        if not isinstance(item, dict):
            errors.append(f"{prefix}：必须是对象。")
            continue
        if item.get("enabled", True) is False:
            continue

        target_raw = item.get("dist")
        if target_raw in (None, ""):
            target_raw = item.get("target")
        source = item.get("source")
        sources_raw = item.get("sources")
        replacements_raw = item.get("replacements")
        rtype_raw = item.get("type")
        name = item.get("name")
        description = str(item.get("description", "") or "")
        action = str(item.get("action", default_action) or default_action).strip().lower()
        lang = str(item.get("lang", default_lang)).strip()

        if target_raw in (None, ""):
            errors.append(f"{prefix}：缺少字段 dist（或 target）。")
            continue

        if sources_raw is not None:
            # 键值对批量形式：{"资源名": "图标文件", ...}，仅用于资源任务
            if not isinstance(sources_raw, dict) or not sources_raw:
                errors.append(f"{prefix}：sources 必须是非空对象（资源名 → 文件路径）。")
                continue
            if source not in (None, "") or name not in (None, ""):
                errors.append(f"{prefix}：使用 sources 时不能再写 source 或 name。")
                continue
            if rtype_raw in (None, ""):
                errors.append(f"{prefix}：sources 批量任务必须显式指定 type。")
                continue
            rtype = _normalize_type(rtype_raw)
            if rtype in COPY_TYPE_NAMES or rtype in TEXT_TYPE_NAMES:
                errors.append(f"{prefix}：file/dir/text 任务不支持 sources 键值对。")
                continue
            if action not in SUPPORTED_ACTIONS:
                errors.append(
                    f"{prefix}：不支持的 action「{action}」，可选 {', '.join(sorted(SUPPORTED_ACTIONS))}。"
                )
                continue
            dist = _resolve_path(target_raw, base)
            pairs, bad = [], False
            for key, value in sources_raw.items():
                res_name = str(key).strip()
                if not res_name or value in (None, ""):
                    errors.append(f"{prefix}：sources 中存在空的资源名或文件路径。")
                    bad = True
                    break
                if "," in rtype or "," in res_name:
                    errors.append(f"{prefix}：type / 资源名中不能包含英文逗号。")
                    bad = True
                    break
                pairs.append((res_name, _resolve_path(value, base)))
            if bad:
                continue
            for res_name, src_path in pairs:
                seq += 1
                tasks.append(
                    {
                        "kind": "resource",
                        "seq": seq,
                        "index": idx,
                        "target": dist,
                        "type": rtype,
                        "name": res_name,
                        "source": src_path,
                        "action": action,
                        "lang": lang,
                        "description": description,
                    }
                )
            continue

        kind = None
        if rtype_raw in (None, ""):
            # 省略 type 时按 dist 自动判断为 file / dir（仅简单任务）
            dist_path = _resolve_path(target_raw, base)
            if dist_path.is_dir():
                kind = "dir"
            elif dist_path.is_file():
                if dist_path.suffix.lower() in PE_SUFFIXES:
                    errors.append(
                        f"{prefix}：dist 是 exe/dll，省略 type 时请改用资源替换（如 type=ICONGROUP）。"
                    )
                    continue
                kind = "file"
            else:
                errors.append(
                    f"{prefix}：缺少 type；简单任务需要 dist 已存在以便自动判断，或显式写 type=file/dir。"
                )
                continue
        else:
            rtype = _normalize_type(rtype_raw)
            kind = COPY_TYPE_NAMES.get(rtype)
            if kind is None:
                kind = TEXT_TYPE_NAMES.get(rtype)
            if kind is None:
                kind = "resource"

        dist = _resolve_path(target_raw, base)

        if kind == "text":
            # 文本字符串替换：dist + replacements，保持原编码
            if source not in (None, "") or sources_raw is not None or name not in (None, ""):
                errors.append(f"{prefix}：text 任务使用 replacements，不支持 source/sources/name。")
                continue
            if replacements_raw is None:
                errors.append(f"{prefix}：text 任务缺少 replacements（原字符串 → 新字符串）。")
                continue
            if not isinstance(replacements_raw, dict) or not replacements_raw:
                errors.append(f"{prefix}：replacements 必须是非空对象（原字符串 → 新字符串）。")
                continue
            if dist.suffix.lower() in PE_SUFFIXES:
                errors.append(f"{prefix}：text 任务的目标不应该是 exe/dll。")
                continue
            if dist.is_dir():
                errors.append(f"{prefix}：text 任务的 dist 必须是文件：{dist}")
                continue
            pairs, bad = [], False
            for old, new in replacements_raw.items():
                if not isinstance(old, str) or old == "":
                    errors.append(f"{prefix}：replacements 的键必须是非空字符串。")
                    bad = True
                    break
                if not isinstance(new, str):
                    errors.append(f"{prefix}：replacements「{old[:20]}」的值必须是字符串。")
                    bad = True
                    break
                if old == new:
                    errors.append(f"{prefix}：replacements「{old[:20]}」的原字符串与新字符串相同。")
                    bad = True
                    break
                pairs.append((old, new))
            if bad:
                continue
            seq += 1
            tasks.append(
                {
                    "kind": "text",
                    "seq": seq,
                    "index": idx,
                    "target": dist,
                    "type": "text",
                    "replacements": pairs,
                    "description": description,
                }
            )
            continue

        if source in (None, ""):
            errors.append(f"{prefix}：缺少字段 source（或 sources）。")
            continue

        src = _resolve_path(source, base)

        if kind in ("file", "dir"):
            if "," in str(kind):
                errors.append(f"{prefix}：type 中不能包含英文逗号。")
                continue
            if kind == "file":
                if dist.suffix.lower() in PE_SUFFIXES:
                    errors.append(
                        f"{prefix}：file 任务的目标不应该是 exe/dll（请用资源替换 type=ICONGROUP 等）。"
                    )
                    continue
                if src.suffix.lower() in PE_SUFFIXES:
                    errors.append(f"{prefix}：file 任务的 source 不应是 exe/dll。")
                    continue
            seq += 1
            tasks.append(
                {
                    "kind": kind,
                    "seq": seq,
                    "index": idx,
                    "target": dist,
                    "source": src,
                    "type": kind,
                    "description": description,
                }
            )
            continue

        if name in (None, ""):
            errors.append(f"{prefix}：资源任务缺少字段 name。")
            continue
        if action not in SUPPORTED_ACTIONS:
            errors.append(
                f"{prefix}：不支持的 action「{action}」，可选 {', '.join(sorted(SUPPORTED_ACTIONS))}。"
            )
            continue
        name = str(name).strip()
        if "," in rtype or "," in name:
            errors.append(f"{prefix}：type / name 中不能包含英文逗号。")
            continue
        seq += 1
        tasks.append(
            {
                "kind": "resource",
                "seq": seq,
                "index": idx,
                "target": dist,
                "type": rtype,
                "name": name,
                "source": src,
                "action": action,
                "lang": lang,
                "description": description,
            }
        )
    if errors:
        raise ActionError("配置校验失败：\n" + "\n".join(errors))
    if not tasks:
        raise ActionError("配置中没有可执行的任务（可能全部被禁用）。")

    return {
        "name": str(raw.get("name", path.stem)),
        "description": str(raw.get("description", "") or ""),
        "tasks": tasks,
        "path": path,
    }


def _run_reshack(args, log_path: Path, pass_log: bool = True):
    """执行图标杀手一次，返回 (日志文本, 错误消息)。

    pass_log=False 时由脚本自身的 Log= 指定日志（-script 模式）。
    """
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = [RESHACK_PATH, *args]
    if pass_log:
        cmd += ["-log", str(log_path)]
    try:
        subprocess.run(
            cmd,
            check=False,
            timeout=RH_TIMEOUT,
            creationflags=flags,
            capture_output=True,
        )
    except subprocess.TimeoutExpired:
        return None, f"图标杀手执行超时（{RH_TIMEOUT} 秒）"
    except OSError as exc:
        return None, f"无法启动图标杀手：{exc}"
    try:
        text = log_path.read_bytes().decode("utf-16", errors="replace")
    except OSError as exc:
        return None, f"读取图标杀手日志失败：{exc}"
    return text, None


def _log_has_error(text: str) -> bool:
    lowered = text.lower()
    return ("错误" in text) or ("失败" in text) or ("error" in lowered)


def _error_snippet(text: str) -> str:
    for line in text.splitlines():
        cleaned = line.strip("\x00 \t\r\n")
        if not cleaned:
            continue
        if "错误" in cleaned or "失败" in cleaned or "error" in cleaned.lower():
            return cleaned[:160]
    return "未知错误"


def _verify_task(task, run_dir: Path):
    """回读校验：提取目标资源并与源文件比对 MD5。

    返回 (True 一致 / False 不一致 / None 无法校验, 说明)。
    """
    ext = VERIFY_EXTS.get(task["type"])
    if not ext:
        return None, "该资源类型不支持回读校验"
    out = run_dir / f"verify_{task['seq']}{ext}"
    text, err = _run_reshack(
        [
            "-open",
            str(task["target"]),
            "-save",
            str(out),
            "-action",
            "extract",
            "-mask",
            f"{task['type']},{task['name']},{task['lang']}",
        ],
        run_dir / f"verify_{task['seq']}.log",
    )
    if err:
        return None, err
    if not out.is_file():
        return None, "回读提取未生成文件"
    try:
        src_hash = hashlib.md5(task["source"].read_bytes()).hexdigest()
        out_hash = hashlib.md5(out.read_bytes()).hexdigest()
    except OSError as exc:
        return None, f"回读校验读取失败：{exc}"
    if src_hash == out_hash:
        return True, "回读校验一致"
    note = f"回读校验不一致（源 {src_hash[:8]}…，目标 {out_hash[:8]}…）"
    if task["action"] == "addskip":
        note += "；资源已存在时 addskip 会跳过，此情况属正常"
    return False, note


def _copy_md5_matches(src: Path, dst: Path):
    try:
        return hashlib.md5(src.read_bytes()).hexdigest() == hashlib.md5(dst.read_bytes()).hexdigest()
    except OSError as exc:
        return exc


def _apply_copy_task(task, stamp_dir: Path):
    """处理 type=file / type=dir 的简单复制任务。返回 (status, note)。"""
    dist = task["target"]
    src = task["source"]
    idx = task["index"]

    if task["kind"] == "file":
        if not src.is_file():
            return "fail", f"源文件不存在：{src}"
        if not dist.is_file():
            return "fail", f"目标文件不存在：{dist}"
        try:
            if os.path.samefile(src, dist):
                return "fail", "源与目标是同一个文件"
        except OSError:
            pass
        backup_dir = stamp_dir / "files"
        backup_path = backup_dir / f"{idx}_{dist.name}"
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dist, backup_path)
            log.info("已备份 %s -> %s", dist, backup_path)
        except OSError as exc:
            return "fail", f"备份失败（可能被占用或无权限）：{exc}"
        try:
            shutil.copy2(src, dist)
        except OSError as exc:
            return "fail", f"覆盖失败：{exc}"
        matched = _copy_md5_matches(src, dist)
        if matched is True:
            log.info("文件图标覆盖完成：%s -> %s", src, dist)
            return "ok", "已覆盖并回读校验一致"
        if matched is False:
            return "warn", "已覆盖，但回读 MD5 不一致"
        return "warn", f"已覆盖，但回读校验失败：{matched}"

    # dir
    if not src.is_dir():
        return "fail", f"源目录不存在：{src}"
    if not dist.is_dir():
        return "fail", f"目标目录不存在：{dist}"
    try:
        if src.resolve() == dist.resolve():
            return "fail", "源与目标是同一个目录"
    except OSError:
        pass
    files = sorted(p for p in src.iterdir() if p.is_file())
    if not files:
        return "fail", "源目录中没有文件"
    subdirs = sum(1 for p in src.iterdir() if p.is_dir())

    backup_dir = stamp_dir / "dirs"
    backup_path = backup_dir / f"{idx}_{dist.name}"
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(dist, backup_path)
        log.info("已备份目录 %s -> %s", dist, backup_path)
    except OSError as exc:
        return "fail", f"备份目标目录失败，已跳过：{exc}"

    ok, fails, mismatches = 0, [], []
    for f in files:
        try:
            shutil.copy2(f, dist / f.name)
            ok += 1
            matched = _copy_md5_matches(f, dist / f.name)
            if matched is not True:
                mismatches.append(f.name)
        except OSError as exc:
            fails.append(f"{f.name}: {exc}")
            log.error("目录覆盖失败 %s -> %s：%s", f, dist, exc)
    log.info("目录图标覆盖完成：%s -> %s，成功 %d，失败 %d", src, dist, ok, len(fails))

    extra = f"（忽略 {subdirs} 个子目录）" if subdirs else ""
    if fails:
        detail = "；".join(fails[:5])
        status = "warn" if ok else "fail"
        return status, f"成功 {ok} 个，失败 {len(fails)} 个：{detail}{extra}"
    if mismatches:
        return "warn", f"已覆盖 {ok} 个，回读 MD5 不一致：{', '.join(mismatches[:5])}{extra}"
    return "ok", f"已覆盖 {ok} 个文件并回读校验一致{extra}"


def _decode_text_bytes(data: bytes):
    """按 BOM / UTF-8 / GB18030 解码，返回 (文本, codec, bom) 或 (None, None, None)。"""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8"), "utf-8", b"\xef\xbb\xbf"
    if data.startswith(b"\xff\xfe\x00\x00"):
        return data[4:].decode("utf-32-le"), "utf-32-le", b"\xff\xfe\x00\x00"
    if data.startswith(b"\x00\x00\xfe\xff"):
        return data[4:].decode("utf-32-be"), "utf-32-be", b"\x00\x00\xfe\xff"
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le"), "utf-16-le", b"\xff\xfe"
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be"), "utf-16-be", b"\xfe\xff"
    for codec in ("utf-8", "gb18030"):
        try:
            return data.decode(codec), codec, b""
        except UnicodeDecodeError:
            continue
    return None, None, None


def _apply_text_task(task, stamp_dir: Path):
    """处理 type=text 的文本字符串替换。返回 (status, note)。"""
    dist = task["target"]
    idx = task["index"]
    pairs = task["replacements"]

    if not dist.is_file():
        return "fail", f"目标文件不存在：{dist}"
    try:
        data = dist.read_bytes()
    except OSError as exc:
        return "fail", f"读取目标失败：{exc}"
    try:
        text, codec, bom = _decode_text_bytes(data)
    except UnicodeDecodeError as exc:
        return "fail", f"文本解码失败（{exc}）"
    if text is None:
        return "fail", "无法识别文本编码（支持 UTF-8 / UTF-16 / UTF-32 / GB18030）"

    total = 0
    hits = []
    for old, new in pairs:
        count = text.count(old)
        if count:
            text = text.replace(old, new)
            total += count
            hits.append((old, count))
    if total == 0:
        log.warning("文本替换未命中：%s", dist)
        return "warn", "未找到要替换的字符串，文件未修改"

    backup_dir = stamp_dir / "text"
    backup_path = backup_dir / f"{idx}_{dist.name}"
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dist, backup_path)
        log.info("已备份 %s -> %s", dist, backup_path)
    except OSError as exc:
        return "fail", f"备份失败（可能被占用或无权限）：{exc}"

    try:
        encoded = bom + text.encode(codec)
    except UnicodeEncodeError as exc:
        return "fail", f"新文本无法用原编码 {codec} 表示：{exc}"

    tmp_path = dist.with_name(dist.name + ".icon_tool_tmp")
    try:
        tmp_path.write_bytes(encoded)
        shutil.copymode(dist, tmp_path)
        os.replace(tmp_path, dist)
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return "fail", f"写入失败（可能只读或被占用）：{exc}"

    try:
        read_back, _, _ = _decode_text_bytes(dist.read_bytes())
    except (OSError, UnicodeDecodeError) as exc:
        return "warn", f"已写入 {total} 处，但回读校验失败：{exc}"
    if read_back != text:
        return "warn", f"已写入 {total} 处，但回读内容与预期不一致"

    detail = "，".join(f"「{old[:16]}」×{count}" for old, count in hits[:5])
    log.info("文本替换完成：%s，共 %d 处（%s）", dist, total, detail)
    return "ok", f"已替换 {total} 处（{len(hits)} 组命中）并回读校验一致"


def apply_resource_config(config_path: str):
    """按配置批量替换目标资源 / 覆盖文件图标。返回 (level, msg)；配置级问题抛 ActionError。"""
    config = load_resource_config(config_path)
    tasks = config["tasks"]
    copy_tasks = [t for t in tasks if t["kind"] in ("file", "dir")]
    text_tasks = [t for t in tasks if t["kind"] == "text"]
    resource_tasks = [t for t in tasks if t["kind"] == "resource"]

    if resource_tasks and not Path(RESHACK_PATH).is_file():
        raise ActionError(f"未找到图标杀手（Resource Hacker）：{RESHACK_PATH}")

    stamp_dir = new_backup_stamp()
    resources_backup = stamp_dir / "resources"

    results = []
    any_ok = False
    log.info(
        "开始执行配置「%s」：%d 个任务（文件/目录 %d 个，文本 %d 个，资源 %d 个）",
        config["name"],
        len(tasks),
        len(copy_tasks),
        len(text_tasks),
        len(resource_tasks),
    )

    # 1) 简单文件/目录覆盖（保持配置顺序）
    for task in copy_tasks:
        status, note = _apply_copy_task(task, stamp_dir)
        results.append((task, status, note))
        if status != "fail":
            any_ok = True
        if status == "fail":
            log.error("[%s] %s：%s", task["kind"], task["target"], note)
        else:
            log.info("[%s] %s -> %s：%s", task["kind"], task["source"], task["target"], note)

    # 2) 文本字符串替换（保持配置顺序）
    for task in text_tasks:
        status, note = _apply_text_task(task, stamp_dir)
        results.append((task, status, note))
        if status != "fail":
            any_ok = True
        if status == "fail":
            log.error("[text] %s：%s", task["target"], note)
        else:
            log.info("[text] %s：%s", task["target"], note)

    # 3) 资源任务（按目标分组，同一目标只备份一次）
    if resource_tasks:
        groups, order = {}, []
        for task in resource_tasks:
            key = str(task["target"])
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(task)

        run_root = Path(tempfile.mkdtemp(prefix="icon_tool_rh_"))
        try:
            for group_no, key in enumerate(order, 1):
                target = groups[key][0]["target"]
                group = groups[key]

                if not target.is_file():
                    for task in group:
                        results.append((task, "fail", f"目标文件不存在：{target}"))
                    log.error("目标文件不存在：%s", target)
                    continue
                try:
                    with target.open("rb") as fh:
                        is_pe = fh.read(2) == b"MZ"
                except OSError as exc:
                    for task in group:
                        results.append((task, "fail", f"读取目标失败：{exc}"))
                    log.error("读取目标失败 %s：%s", target, exc)
                    continue
                if not is_pe:
                    for task in group:
                        results.append((task, "fail", f"目标不是 PE 文件（exe/dll）：{target}"))
                    log.error("目标不是 PE 文件：%s", target)
                    continue

                backup_path = resources_backup / f"{group_no}_{target.name}"
                try:
                    resources_backup.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup_path)
                    log.info("已备份 %s -> %s", target, backup_path)
                except OSError as exc:
                    for task in group:
                        results.append((task, "fail", f"备份失败（可能被占用或无权限），已跳过：{exc}"))
                    log.error("备份 %s 失败：%s", target, exc)
                    continue

                runnable = []
                for task in group:
                    if not task["source"].is_file():
                        results.append((task, "fail", f"替换文件不存在：{task['source']}"))
                        log.error("替换文件不存在：%s", task["source"])
                    else:
                        runnable.append(task)
                if not runnable:
                    continue

                # 同一目标的多条资源命令写进一个脚本，一次打开/保存完成全部替换
                script_path = run_root / f"script_{group_no}.txt"
                script_log = run_root / f"script_{group_no}.log"
                script_lines = [
                    "[FILENAMES]",
                    f'Exe="{target}"',
                    f'SaveAs="{target}"',
                    f'Log="{script_log}"',
                    "",
                    "[COMMANDS]",
                ]
                for task in runnable:
                    script_lines.append(
                        f'-{task["action"]} "{task["source"]}", '
                        f'{task["type"]},{task["name"]},{task["lang"]}'
                    )
                try:
                    script_path.write_text("\n".join(script_lines), encoding="utf-16")
                except OSError as exc:
                    for task in runnable:
                        results.append((task, "fail", f"写入批量脚本失败：{exc}"))
                    log.error("写入批量脚本失败 %s：%s", script_path, exc)
                    continue

                log.info("单次批量执行 %d 条资源命令 -> %s", len(runnable), target)
                text, err = _run_reshack(
                    ["-script", str(script_path)], script_log, pass_log=False
                )
                if err:
                    for task in runnable:
                        results.append((task, "fail", err))
                        log.error("[%s,%s] %s：%s", task["type"], task["name"], target, err)
                    continue

                changed = set()
                for log_line in text.splitlines():
                    cleaned = log_line.strip("\x00 \t\r\n")
                    match = re.match(
                        r"^(?:修改|添加|删除|重命名):\s*([^,]+),([^,]*),([^,]*)$",
                        cleaned,
                    )
                    if match:
                        changed.add((match.group(1).strip().upper(), match.group(2).strip()))
                global_error = _log_has_error(text)
                snippet = _error_snippet(text) if global_error else ""
                if "成功" not in text:
                    for task in runnable:
                        results.append(
                            (task, "fail", "图标杀手未能完成写入（目标可能只读、被占用或权限不足）")
                        )
                        log.error("[%s,%s] %s：日志无成功标记", task["type"], task["name"], target)
                    continue

                for task in runnable:
                    if (task["type"].upper(), task["name"]) not in changed:
                        if global_error:
                            results.append((task, "fail", f"图标杀手报告错误：{snippet}"))
                            log.error("[%s,%s] %s：%s", task["type"], task["name"], target, snippet)
                        else:
                            results.append(
                                (
                                    task,
                                    "warn",
                                    "未检测到实际修改（资源名可能不匹配，或 addskip 因资源已存在而跳过）",
                                )
                            )
                            log.warning(
                                "[%s,%s] %s：日志无修改/添加记录，按未生效处理",
                                task["type"],
                                task["name"],
                                target,
                            )
                        continue

                    status, note = _verify_task(task, run_root)
                    if status is True:
                        results.append((task, "ok", "回读校验一致"))
                        any_ok = True
                    elif status is False:
                        results.append((task, "warn", note))
                        any_ok = True
                    elif note == "该资源类型不支持回读校验":
                        results.append((task, "ok", "已完成（该资源类型不支持回读校验）"))
                        any_ok = True
                    else:
                        results.append((task, "warn", f"已写入，但无法回读校验：{note}"))
                        any_ok = True
                    log.info(
                        "资源替换完成：%s,%s -> %s：%s",
                        task["type"],
                        task["name"],
                        target,
                        note,
                    )
        finally:
            shutil.rmtree(run_root, ignore_errors=True)

    if any_ok:
        refresh_icon_cache()

    ok = sum(1 for _, status, _ in results if status == "ok")
    warn = sum(1 for _, status, _ in results if status == "warn")
    fail = sum(1 for _, status, _ in results if status == "fail")
    tags = {"ok": "成功", "warn": "警告", "fail": "失败"}
    lines = []
    for task, status, note in results:
        if task["kind"] == "resource":
            label = f"{task['type']},{task['name']}"
        elif task["kind"] == "text":
            label = f"text 替换 -> {task['target'].name}"
        else:
            label = f"{task['kind']} {task['source'].name} -> {task['target'].name}"
        lines.append(f"[{tags[status]}] {label}：{note}")
    detail = "\n".join(lines[:12])
    if len(lines) > 12:
        detail += "\n…（更多见日志页面）"
    backup_note = f"\n\n原文件备份：{stamp_dir}" if stamp_dir.is_dir() else ""
    header = f"配置「{config['name']}」执行完成：成功 {ok}，警告 {warn}，失败 {fail}。"
    level = "ok" if warn == 0 and fail == 0 else "warn"
    log.info("配置「%s」结果：成功 %d，警告 %d，失败 %d", config["name"], ok, warn, fail)
    return level, header + "\n\n" + detail + backup_note
