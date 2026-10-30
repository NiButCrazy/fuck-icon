"""tkinter 图形界面：主页（两个替换动作区）+ 日志子页。

界面文案规范：不使用 ① ★ 之类装饰符号，仅 ✔/✘ 允许（用户明确要求）。
"""

import os
import queue
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.applog import LOG_PATH, log, log_queue
from app.config import (
    CONFIGS_DIR,
    DEFAULT_HTML_ICO,
    DEFAULT_ICON_SRC,
    DEFAULT_VSCODE_DIR,
    HTML_TYPE_NAME,
    ICON_SUFFIXES,
    PREVIEW_BOX_HTML,
    PREVIEW_BOX_VSCODE,
    PROJECT_DIR,
    QUICK_CHECK_FILE,
)
from app.errors import ActionError
from app.html_assoc import apply_html_icon, detect_html_handler
from app.preview import PIL_AVAILABLE, load_icon_photo
from app.resource_patch import apply_resource_config, list_configs, load_resource_config
from app.vscode_icons import apply_vscode_icons, resolve_win32_dir


def report_unhandled(root, exc_type, exc_value, tb):
    """全局异常兜底：完整 traceback 进日志，摘要弹窗，避免异常被静默吞掉。"""
    text = "".join(traceback.format_exception(exc_type, exc_value, tb))
    log.critical("未捕获异常：\n%s", text)
    try:
        messagebox.showerror(
            "未捕获异常", f"{exc_value}\n\n详情见日志页面。", parent=root
        )
    except Exception:
        pass


class App:
    def __init__(self, root: tk.Tk, no_admin: bool):
        self.root = root
        self.no_admin = no_admin
        self.busy = False
        self.action_buttons = []
        self._vscode_photo = None
        self._html_photo = None

        root.title("图标替换工具 - 去他妈的微软式图标")
        root.geometry("880x880")
        root.minsize(780, 720)
        root.report_callback_exception = self._on_callback_error

        self.container = ttk.Frame(root)
        self.container.pack(fill="both", expand=True)

        self._build_main_page()
        self._build_log_page()
        self.show_main()

        # 按主页内容所需的最小尺寸定型，避免大窗口留白；切换日志页时窗口不跳动
        self.root.update_idletasks()
        self.root.geometry(f"{self.root.winfo_reqwidth()}x{self.root.winfo_reqheight()}")

        self.root.after(200, self._pump_logs)
        root.deiconify()
        log.info("程序启动，管理员权限：%s", "否" if no_admin else "是")
        if not PIL_AVAILABLE:
            log.warning("未检测到 Pillow，图标预览不可用（pip install pillow 可启用）")

    # ---------- 主页 ----------

    def _build_main_page(self):
        frame = ttk.Frame(self.container)
        self.main_frame = frame

        if self.no_admin:
            tip = tk.Label(
                frame,
                text="当前未以管理员身份运行，写入 VSCode 目录 / 注册表会因权限不足而失败。",
                bg="#fdecea",
                fg="#b3261e",
                anchor="w",
                padx=8,
                pady=4,
            )
            tip.pack(fill="x", padx=10, pady=(8, 0))

        lf1 = ttk.LabelFrame(frame, text=" 1. 替换 VSCode 图标 ")
        lf1.pack(fill="x", padx=10, pady=(10, 0))
        lf1.columnconfigure(1, weight=1)

        self.src_var = tk.StringVar(value=DEFAULT_ICON_SRC)
        self.vscode_var = tk.StringVar(value=DEFAULT_VSCODE_DIR)
        self.target_var = tk.StringVar()

        ttk.Label(lf1, text="备份图标目录：").grid(row=0, column=0, sticky="e", padx=(8, 4), pady=4)
        ttk.Entry(lf1, textvariable=self.src_var).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(lf1, text="浏览…", command=lambda: self._browse_dir(self.src_var)).grid(
            row=0, column=2, padx=4, pady=4
        )
        self.src_check = ttk.Label(lf1, text="", foreground="gray")
        self.src_check.grid(row=0, column=3, sticky="w", padx=(0, 8))

        ttk.Label(lf1, text="VS Code 目录：").grid(row=1, column=0, sticky="e", padx=(8, 4), pady=4)
        ttk.Entry(lf1, textvariable=self.vscode_var).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(lf1, text="浏览…", command=lambda: self._browse_dir(self.vscode_var)).grid(
            row=1, column=2, padx=4, pady=4
        )
        self.vscode_check = ttk.Label(lf1, text="", foreground="gray")
        self.vscode_check.grid(row=1, column=3, sticky="w", padx=(0, 8))

        ttk.Label(lf1, text="目标图标目录：").grid(row=2, column=0, sticky="e", padx=(8, 4), pady=4)
        ttk.Entry(lf1, textvariable=self.target_var, state="readonly").grid(
            row=2, column=1, sticky="ew", pady=4
        )
        ttk.Button(lf1, text="重新解析", command=lambda: self._update_target_display(True)).grid(
            row=2, column=2, padx=4, pady=4
        )
        self.target_check = ttk.Label(lf1, text="", foreground="gray")
        self.target_check.grid(row=2, column=3, sticky="w", padx=(0, 8))

        preview_row = ttk.Frame(lf1)
        preview_row.grid(row=3, column=0, columnspan=4, sticky="ew", padx=8, pady=(2, 4))
        preview_row.columnconfigure(0, weight=1)
        self.icon_list = tk.Listbox(preview_row, height=6, exportselection=False)
        self.icon_list.grid(row=0, column=0, sticky="ew")
        list_sb = ttk.Scrollbar(preview_row, orient="vertical", command=self.icon_list.yview)
        list_sb.grid(row=0, column=1, sticky="ns")
        self.icon_list.configure(yscrollcommand=list_sb.set)
        self.icon_list.bind("<<ListboxSelect>>", self._on_icon_select)

        box = tk.Frame(preview_row, width=PREVIEW_BOX_VSCODE + 20, height=PREVIEW_BOX_VSCODE + 20)
        box.grid(row=0, column=2, padx=(10, 0))
        box.grid_propagate(False)
        self.vscode_preview = ttk.Label(
            box, text="选择左侧文件\n预览图标", anchor="center", justify="center", foreground="gray"
        )
        self.vscode_preview.place(relx=0.5, rely=0.5, anchor="center")

        btn1 = ttk.Button(lf1, text="替换 VSCode 图标", command=lambda: self._run_action(self._do_replace_vscode))
        btn1.grid(row=4, column=0, columnspan=4, pady=(0, 10))
        self.action_buttons.append(btn1)

        lf2 = ttk.LabelFrame(frame, text=" 2. 替换 HTML 文件图标 ")
        lf2.pack(fill="x", padx=10, pady=(10, 0))
        lf2.columnconfigure(1, weight=1)

        ttk.Label(lf2, text="当前接管软件：").grid(row=0, column=0, sticky="e", padx=(8, 4), pady=4)
        self.handler_var = tk.StringVar()
        ttk.Entry(lf2, textvariable=self.handler_var, state="readonly").grid(
            row=0, column=1, sticky="ew", pady=4
        )
        ttk.Button(lf2, text="重新检测", command=lambda: self._update_handler_display(True)).grid(
            row=0, column=2, padx=4, pady=4
        )

        ttk.Label(lf2, text="目标图标文件：").grid(row=1, column=0, sticky="e", padx=(8, 4), pady=4)
        self.html_ico_var = tk.StringVar(value=DEFAULT_HTML_ICO)
        ttk.Entry(lf2, textvariable=self.html_ico_var).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(lf2, text="浏览…", command=self._browse_ico).grid(row=1, column=2, padx=4, pady=4)
        self.ico_check = ttk.Label(lf2, text="", foreground="gray")
        self.ico_check.grid(row=1, column=3, sticky="w", padx=(0, 8))

        ico_box = tk.Frame(lf2, width=PREVIEW_BOX_HTML + 20, height=PREVIEW_BOX_HTML + 20)
        ico_box.grid(row=1, column=4, padx=(0, 8))
        ico_box.grid_propagate(False)
        self.html_preview = ttk.Label(ico_box, text="无预览", anchor="center", foreground="gray")
        self.html_preview.place(relx=0.5, rely=0.5, anchor="center")

        ttk.Label(lf2, text="文件描述：").grid(row=2, column=0, sticky="e", padx=(8, 4), pady=4)
        self.desc_var = tk.StringVar(value=HTML_TYPE_NAME)
        ttk.Entry(lf2, textvariable=self.desc_var).grid(
            row=2, column=1, columnspan=2, sticky="ew", pady=4
        )

        btn2 = ttk.Button(lf2, text="替换 HTML 图标", command=lambda: self._run_action(self._do_replace_html))
        btn2.grid(row=3, column=0, columnspan=5, pady=(0, 10))
        self.action_buttons.append(btn2)

        lf3 = ttk.LabelFrame(frame, text=" 3. 自定义资源替换（配置模板） ")
        lf3.pack(fill="x", padx=10, pady=(10, 0))
        lf3.columnconfigure(1, weight=1)

        ttk.Label(lf3, text="配置文件：").grid(row=0, column=0, sticky="e", padx=(8, 4), pady=4)
        self.config_var = tk.StringVar()
        self.config_combo = ttk.Combobox(lf3, textvariable=self.config_var, values=[])
        self.config_combo.grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(lf3, text="浏览…", command=self._browse_config).grid(row=0, column=2, padx=4, pady=4)
        self.config_check = ttk.Label(lf3, text="", foreground="gray")
        self.config_check.grid(row=0, column=3, sticky="w", padx=(0, 8))

        self.config_preview = scrolledtext.ScrolledText(
            lf3, height=4, state="disabled", wrap="word", font=("Consolas", 9)
        )
        self.config_preview.grid(row=1, column=0, columnspan=4, sticky="ew", padx=8, pady=(0, 4))

        config_btns = ttk.Frame(lf3)
        config_btns.grid(row=2, column=0, columnspan=4, pady=(0, 8))
        ttk.Button(config_btns, text="刷新列表", command=self._refresh_config_list).pack(side="left")
        ttk.Button(config_btns, text="打开配置目录", command=self._open_configs_dir).pack(side="left", padx=(6, 0))
        btn3 = ttk.Button(config_btns, text="执行所选配置", command=lambda: self._run_action(self._do_apply_config))
        btn3.pack(side="left", padx=(6, 0))
        self.action_buttons.append(btn3)

        status = ttk.Frame(frame)
        status.pack(fill="x", side="bottom", padx=10, pady=8)
        self.admin_label = ttk.Label(
            status,
            text="管理员权限：已获取" if not self.no_admin else "管理员权限：未获取",
            foreground="green" if not self.no_admin else "red",
        )
        self.admin_label.pack(side="left")
        ttk.Button(status, text="查看日志 →", command=self.show_log).pack(side="right")
        btn_all = ttk.Button(status, text="一键全部替换", command=lambda: self._run_action(self._do_replace_all))
        btn_all.pack(side="right", padx=(0, 8))
        self.action_buttons.append(btn_all)

        self.src_var.trace_add("write", lambda *_: self.root.after(80, self._refresh_icon_list))
        self.src_var.trace_add("write", lambda *_: self.root.after(80, self._update_checks))
        self.vscode_var.trace_add("write", lambda *_: self.root.after(80, self._update_target_display))
        self.vscode_var.trace_add("write", lambda *_: self.root.after(80, self._update_checks))
        self.html_ico_var.trace_add("write", lambda *_: self.root.after(80, self._update_ico_display))
        self.config_var.trace_add("write", lambda *_: self.root.after(150, self._update_config_display))

        self._refresh_icon_list()
        self._update_checks()
        self._update_target_display()
        self._update_ico_display()
        self._update_handler_display(True)
        self._refresh_config_list()

    def _browse_dir(self, var: tk.StringVar):
        cur = var.get().strip()
        initial = cur if Path(cur).is_dir() else str(PROJECT_DIR)
        chosen = filedialog.askdirectory(initialdir=initial, parent=self.root)
        if chosen:
            var.set(os.path.normpath(chosen))

    def _browse_ico(self):
        cur = self.html_ico_var.get().strip()
        initial = str(Path(cur).parent) if Path(cur).parent.is_dir() else str(PROJECT_DIR)
        chosen = filedialog.askopenfilename(
            initialdir=initial,
            filetypes=[("图标文件", "*.ico"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if chosen:
            self.html_ico_var.set(os.path.normpath(chosen))

    def _set_check(self, label: ttk.Label, state: str, text: str):
        colors = {"ok": "green", "bad": "#b3261e", "none": "gray"}
        label.configure(text=text, foreground=colors[state])

    def _update_checks(self):
        raw = self.src_var.get().strip()
        if not raw:
            self._set_check(self.src_check, "none", "—")
        elif Path(raw).is_dir():
            count = sum(
                1 for p in Path(raw).iterdir() if p.is_file() and p.suffix.lower() in ICON_SUFFIXES
            )
            self._set_check(self.src_check, "ok", f"✔ 存在（{count} 个图标）")
        else:
            self._set_check(self.src_check, "bad", "✘ 文件夹不存在")
        raw = self.vscode_var.get().strip()
        if not raw:
            self._set_check(self.vscode_check, "none", "—")
        elif Path(raw).is_dir():
            self._set_check(self.vscode_check, "ok", "✔ 存在")
        else:
            self._set_check(self.vscode_check, "bad", "✘ 文件夹不存在")

    def _update_target_display(self, log_result=False):
        raw = self.vscode_var.get().strip()
        if not raw:
            self.target_var.set("（VS Code 目录为空）")
            self._set_check(self.target_check, "none", "—")
            return
        target, err = resolve_win32_dir(Path(raw))
        if target is not None:
            self.target_var.set(str(target))
            self._set_check(self.target_check, "ok", "✔ 已定位")
            if log_result:
                log.info("目标目录解析成功：%s", target)
        else:
            self.target_var.set(f"✘ {err}")
            self._set_check(self.target_check, "bad", "✘ 解析失败")
            if log_result:
                log.error("目标目录解析失败：%s", err)

    def _refresh_icon_list(self):
        prev = None
        sel = self.icon_list.curselection()
        if sel:
            prev = self.icon_list.get(sel[0])
        self.icon_list.delete(0, "end")
        raw = self.src_var.get().strip()
        names = []
        if raw and Path(raw).is_dir():
            names = sorted(
                p.name
                for p in Path(raw).iterdir()
                if p.is_file() and p.suffix.lower() in ICON_SUFFIXES
            )
        for name in names:
            self.icon_list.insert("end", name)
        if not names:
            self._show_placeholder(self.vscode_preview, "选择左侧文件\n预览图标", "_vscode_photo")
            return
        idx = names.index(prev) if prev in names else (
            names.index(QUICK_CHECK_FILE) if QUICK_CHECK_FILE in names else 0
        )
        self.icon_list.selection_set(idx)
        self.icon_list.see(idx)
        self._on_icon_select()

    def _on_icon_select(self, _event=None):
        sel = self.icon_list.curselection()
        if not sel:
            return
        name = self.icon_list.get(sel[0])
        path = Path(self.src_var.get().strip()) / name
        self._show_preview(self.vscode_preview, path, PREVIEW_BOX_VSCODE, "_vscode_photo")

    def _update_ico_display(self, log_result=False):
        raw = self.html_ico_var.get().strip()
        if not raw:
            self._set_check(self.ico_check, "none", "—")
            self._show_placeholder(self.html_preview, "无预览", "_html_photo")
            return
        path = Path(raw)
        if path.is_file():
            self._set_check(self.ico_check, "ok", "✔ 存在")
            self._show_preview(self.html_preview, path, PREVIEW_BOX_HTML, "_html_photo")
            if log_result:
                log.info("图标文件校验通过：%s", path)
        else:
            self._set_check(self.ico_check, "bad", "✘ 文件不存在")
            self._show_placeholder(self.html_preview, "无法预览", "_html_photo")
            if log_result:
                log.error("图标文件不存在：%s", path)

    def _show_preview(self, label: ttk.Label, path: Path, box: int, attr: str):
        try:
            photo = load_icon_photo(path, box)
        except Exception as exc:
            log.warning("预览失败 %s：%s", path, exc)
            setattr(self, attr, None)
            self._show_placeholder(label, f"无法预览\n{path.name}", attr)
            return
        setattr(self, attr, photo)
        label.configure(image=photo, text="")

    def _show_placeholder(self, label: ttk.Label, text: str, attr: str):
        setattr(self, attr, None)
        label.configure(image="", text=text, foreground="gray")

    def _update_handler_display(self, log_result=False):
        progid, name, source = detect_html_handler()
        if progid is None:
            self.handler_var.set("未检测到 .html 关联")
            if log_result:
                log.warning("未检测到 .html 的接管软件")
            return
        self.handler_var.set(f"{name}（ProgId: {progid} · {source}）")
        if log_result:
            log.info("当前 .html 接管软件：%s（ProgId: %s，来源：%s）", name, progid, source)

    def _refresh_config_list(self):
        paths = [str(p) for p in list_configs()]
        self.config_combo.configure(values=paths)
        if paths and not self.config_var.get().strip():
            self.config_var.set(paths[0])
        self._update_config_display()

    def _update_config_display(self, log_result=False):
        raw = self.config_var.get().strip()
        if not raw:
            self._set_check(self.config_check, "none", "—")
            self._set_config_preview("未选择配置文件。可在 configs 目录放置 JSON 配置，或点击「浏览…」。")
            return
        try:
            config = load_resource_config(raw)
        except ActionError as exc:
            self._set_check(self.config_check, "bad", "✘ 配置无效")
            self._set_config_preview(str(exc))
            if log_result:
                log.error("配置校验失败：%s", exc)
            return
        self._set_check(self.config_check, "ok", f"✔ 有效（{len(config['tasks'])} 个任务）")
        lines = []
        if config["description"]:
            lines.append(config["description"])
        for idx, task in enumerate(config["tasks"], 1):
            extra = f"（{task['description']}）" if task["description"] else ""
            if task["kind"] == "resource":
                action = "" if task["action"] == "addoverwrite" else f" [{task['action']}]"
                lines.append(
                    f"{idx}. [{task['type']}] {task['name']}{action} ← "
                    f"{task['source'].name} → {task['target']}{extra}"
                )
            else:
                lines.append(f"{idx}. [{task['kind']}] ← {task['source']} → {task['target']}{extra}")
        self._set_config_preview("\n".join(lines))
        if log_result:
            log.info("配置「%s」校验通过：%d 个任务", config["name"], len(config["tasks"]))

    def _set_config_preview(self, text: str):
        self.config_preview.configure(state="normal")
        self.config_preview.delete("1.0", "end")
        self.config_preview.insert("1.0", text)
        self.config_preview.configure(state="disabled")

    def _browse_config(self):
        initial = str(CONFIGS_DIR) if CONFIGS_DIR.is_dir() else str(PROJECT_DIR)
        chosen = filedialog.askopenfilename(
            initialdir=initial,
            filetypes=[("JSON 配置", "*.json"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if chosen:
            self.config_var.set(os.path.normpath(chosen))

    def _open_configs_dir(self):
        try:
            CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(CONFIGS_DIR))
        except OSError as exc:
            log.error("打开配置目录失败：%s", exc)
            messagebox.showerror("打开失败", f"无法打开配置目录：{exc}", parent=self.root)

    # ---------- 日志子页 ----------

    def _build_log_page(self):
        frame = ttk.Frame(self.container)
        self.log_frame = frame

        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", padx=10, pady=(8, 4))
        ttk.Button(toolbar, text="← 返回主页", command=self.show_main).pack(side="left")
        ttk.Button(toolbar, text="刷新显示", command=self._flush_and_scroll).pack(side="left", padx=(6, 0))
        ttk.Button(toolbar, text="打开日志文件", command=self._open_log_file).pack(side="left", padx=(6, 0))
        ttk.Button(toolbar, text="清空显示", command=self._clear_log).pack(side="left", padx=(6, 0))
        ttk.Label(toolbar, text=LOG_PATH.name, foreground="gray").pack(side="right")

        self.log_text = scrolledtext.ScrolledText(
            frame, state="disabled", wrap="none", font=("Consolas", 9)
        )
        self.log_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def show_main(self):
        self.log_frame.pack_forget()
        self.main_frame.pack(fill="both", expand=True)

    def show_log(self):
        self.main_frame.pack_forget()
        self.log_frame.pack(fill="both", expand=True)
        self._flush_and_scroll()

    def _append_log_line(self, line: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        last = int(self.log_text.index("end-1c").split(".")[0])
        if last > 4000:
            self.log_text.delete("1.0", "1000.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _drain_queue(self):
        while True:
            try:
                line = log_queue.get_nowait()
            except queue.Empty:
                return
            self._append_log_line(line)

    def _pump_logs(self):
        self._drain_queue()
        self.root.after(200, self._pump_logs)

    def _flush_and_scroll(self):
        self._drain_queue()
        self.log_text.see("end")

    def _open_log_file(self):
        try:
            os.startfile(str(LOG_PATH))
        except OSError as exc:
            log.error("打开日志文件失败：%s", exc)
            messagebox.showerror("打开失败", f"无法打开日志文件：{exc}", parent=self.root)

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        log.info("已清空日志显示（磁盘日志文件不受影响）")

    # ---------- 动作执行 ----------

    def _run_action(self, func):
        if self.busy:
            return
        self.busy = True
        self.root.config(cursor="watch")
        for btn in self.action_buttons:
            btn.state(["disabled"])
        self.root.update_idletasks()
        try:
            func()
        finally:
            self.busy = False
            self.root.config(cursor="")
            for btn in self.action_buttons:
                btn.state(["!disabled"])

    def _apply_vscode_icons(self):
        level, msg = apply_vscode_icons(self.src_var.get(), self.vscode_var.get())
        self._update_target_display()
        return level, msg

    def _apply_html_icon(self):
        self._update_handler_display()
        return apply_html_icon(self.html_ico_var.get(), self.desc_var.get())

    def _do_replace_vscode(self):
        try:
            level, msg = self._apply_vscode_icons()
        except ActionError as exc:
            log.error("%s", exc)
            messagebox.showerror("无法执行", str(exc), parent=self.root)
            return
        except Exception as exc:
            log.exception("替换 VSCode 图标时发生未预期错误")
            messagebox.showerror("发生错误", f"未预期错误：{exc}\n详见日志页面。", parent=self.root)
            return
        if level == "skip":
            messagebox.showinfo("无需替换", msg, parent=self.root)
        elif level == "warn":
            messagebox.showwarning("部分文件替换失败", msg, parent=self.root)
        else:
            messagebox.showinfo("替换完成", msg, parent=self.root)

    def _do_replace_html(self):
        try:
            _, msg = self._apply_html_icon()
        except ActionError as exc:
            log.error("%s", exc)
            messagebox.showerror("无法执行", str(exc), parent=self.root)
            return
        except Exception as exc:
            log.exception("替换 HTML 图标时发生未预期错误")
            messagebox.showerror("发生错误", f"未预期错误：{exc}\n详见日志页面。", parent=self.root)
            return
        messagebox.showinfo("替换完成", msg, parent=self.root)

    def _do_replace_all(self):
        parts = []
        had_fail = False
        for name, func in (
            ("VSCode 图标", self._apply_vscode_icons),
            ("HTML 图标", self._apply_html_icon),
        ):
            try:
                level, msg = func()
                if level == "warn":
                    had_fail = True
                tag = "（已跳过）" if level == "skip" else ""
                parts.append(f"【{name}】{tag}\n{msg}")
            except ActionError as exc:
                had_fail = True
                log.error("[%s] %s", name, exc)
                parts.append(f"【{name}】失败：{exc}")
            except Exception as exc:
                had_fail = True
                log.exception("[%s] 未预期错误", name)
                parts.append(f"【{name}】失败：未预期错误：{exc}（见日志）")
        text = "\n\n".join(parts)
        if had_fail:
            messagebox.showwarning("一键替换完成（含失败项）", text + "\n\n详情见日志页面。", parent=self.root)
        else:
            messagebox.showinfo("一键替换完成", text, parent=self.root)

    def _do_apply_config(self):
        try:
            level, msg = apply_resource_config(self.config_var.get())
        except ActionError as exc:
            log.error("%s", exc)
            messagebox.showerror("无法执行", str(exc), parent=self.root)
            return
        except Exception as exc:
            log.exception("执行资源替换配置时发生未预期错误")
            messagebox.showerror("发生错误", f"未预期错误：{exc}\n详见日志页面。", parent=self.root)
            return
        if level == "warn":
            messagebox.showwarning("配置执行完成（含失败/警告项）", msg, parent=self.root)
        else:
            messagebox.showinfo("配置执行完成", msg, parent=self.root)

    # ---------- 全局异常兜底 ----------

    def _on_callback_error(self, exc_type, exc_value, tb):
        report_unhandled(self.root, exc_type, exc_value, tb)

    def run(self):
        self.root.mainloop()
