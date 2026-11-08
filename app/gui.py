"""tkinter 图形界面：主页（两个替换动作区）+ 日志子页。

界面文案规范：不使用 ① ★ 之类装饰符号，仅 ✔/✘ 允许（用户明确要求）。
"""

import json
import os
import queue
import re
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
    WHITELIST_PATH,
)
from app.errors import ActionError
from app.html_assoc import apply_html_icon, detect_html_handler
from app.preview import PIL_AVAILABLE, load_icon_photo
from app.resource_patch import apply_resource_config, load_resource_config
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


def apply_selection_style(widget):
    """让选区始终为蓝底白字：sel tag 提升到所有高亮 tag 之上。"""
    widget.tag_configure("sel", background="#0078d4", foreground="white")
    widget.tag_raise("sel")
    try:
        widget.configure(inactiveselectbackground="#0078d4")
    except tk.TclError:
        pass


def accent_button(parent, text, command, bg, active):
    """带强调色的主要操作按钮（ttk 的 Windows 主题会忽略背景色，故用 tk.Button）。"""
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg="white",
        activebackground=active,
        activeforeground="white",
        disabledforeground="#e6e6e6",
        relief="flat",
        bd=0,
        padx=16,
        pady=4,
        highlightthickness=0,
        cursor="hand2",
    )


class ResultDialog(tk.Toplevel):
    """执行结果对话框：按 ok / warn / fail 使用不同强调色，正文可复制。"""

    STYLES = {
        "ok": ("#e8f5e9", "#2e7d32", "✔"),
        "warn": ("#fff8e1", "#b26a00", "!"),
        "fail": ("#fdecea", "#b3261e", "✘"),
    }

    def __init__(self, parent, level, title, message, show=True):
        super().__init__(parent)
        self.withdraw()
        bg, accent, mark = self.STYLES.get(level, self.STYLES["ok"])
        self.title(title)
        self.transient(parent)
        self.configure(bg=bg)
        self.minsize(520, 220)
        self._message = message

        header = tk.Frame(self, bg=bg)
        header.pack(fill="x")
        tk.Label(
            header,
            text=mark,
            bg=bg,
            fg=accent,
            font=("Microsoft YaHei UI", 22, "bold"),
        ).pack(side="left", padx=(16, 8), pady=(12, 6))
        tk.Label(
            header,
            text=title,
            bg=bg,
            fg=accent,
            font=("Microsoft YaHei UI", 12, "bold"),
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(0, 16), pady=(12, 6))

        body = tk.Frame(self, bg=bg)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        line_count = message.count("\n") + 1
        text = tk.Text(
            body,
            wrap="word",
            height=max(4, min(16, line_count + 1)),
            width=70,
            relief="solid",
            borderwidth=1,
            font=("Consolas", 9),
            bg="white",
            fg="#202124",
            padx=8,
            pady=8,
        )
        text.pack(side="left", fill="both", expand=True)
        self._text = text
        scroll = ttk.Scrollbar(body, orient="vertical", command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        text.insert("1.0", message)
        self._highlight(text, message)
        apply_selection_style(text)
        text.configure(state="disabled")

        footer = tk.Frame(self, bg=bg)
        footer.pack(fill="x", padx=16, pady=(0, 14))
        self._copy_btn = tk.Button(
            footer, text="复制内容", command=self._copy, relief="flat", padx=12, pady=4
        )
        self._copy_btn.pack(side="left")
        ok_btn = tk.Button(
            footer,
            text="确定",
            command=self.destroy,
            bg=accent,
            fg="white",
            activebackground=accent,
            activeforeground="white",
            relief="flat",
            padx=22,
            pady=4,
        )
        ok_btn.pack(side="right")
        ok_btn.focus_set()
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Return>", lambda _event: self.destroy())

        self.update_idletasks()
        width = max(self.winfo_reqwidth(), 560)
        height = max(self.winfo_reqheight(), 260)
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        if show:
            self.deiconify()
            self.lift()

    def _highlight(self, widget, message):
        widget.tag_configure("r_ok", foreground="#2e7d32", font=("Consolas", 9, "bold"))
        widget.tag_configure("r_warn", foreground="#b26a00", font=("Consolas", 9, "bold"))
        widget.tag_configure("r_fail", foreground="#b3261e", font=("Consolas", 9, "bold"))
        widget.tag_configure("r_header", foreground="#1f3a93", font=("Consolas", 9, "bold"))
        widget.tag_configure("r_path", foreground="#0f7b6c")
        widget.tag_configure("r_note", foreground="gray")
        widget.tag_configure("r_line_ok", background="#e8f5e9")
        widget.tag_configure("r_line_warn", background="#fff8e1")
        widget.tag_configure("r_line_fail", background="#fdecea")

        line_patterns = (
            ("r_line_ok", r"(?m)^\[成功\].*$"),
            ("r_line_warn", r"(?m)^\[警告\].*$"),
            ("r_line_fail", r"(?m)^\[失败\].*$"),
        )
        for tag, pattern in line_patterns:
            for match in re.finditer(pattern, message):
                widget.tag_add(tag, f"1.0+{match.start()}c", f"1.0+{match.end()}c")

        patterns = (
            ("r_ok", r"\[成功\]"),
            ("r_warn", r"\[警告\]"),
            ("r_fail", r"\[失败\]"),
            ("r_header", r"【[^】\n]+】"),
            ("r_header", r"配置「[^」\n]+」"),
            ("r_path", r"(?m)^原文件备份：.+$"),
            ("r_note", r"详情见日志页面"),
            ("r_ok", r"✔"),
            ("r_fail", r"✘"),
            ("r_ok", r"成功 [1-9]\d*"),
            ("r_warn", r"警告 [1-9]\d*"),
            ("r_fail", r"失败 [1-9]\d*"),
        )
        for tag, pattern in patterns:
            for match in re.finditer(pattern, message):
                widget.tag_add(tag, f"1.0+{match.start()}c", f"1.0+{match.end()}c")

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self._message)
        self._copy_btn.configure(text="已复制")
        self.after(1200, lambda: self._copy_btn.configure(text="复制内容"))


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
        self.root.after(300, self._warm_up_result_dialog)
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

        self.preview_row = ttk.Frame(lf1)
        self.preview_row.grid(row=3, column=0, columnspan=4, sticky="ew", padx=8, pady=(2, 4))
        self.preview_row.columnconfigure(0, weight=1)
        self.icon_list = tk.Listbox(self.preview_row, height=6, exportselection=False)
        self.icon_list.grid(row=0, column=0, sticky="ew")
        list_sb = ttk.Scrollbar(self.preview_row, orient="vertical", command=self.icon_list.yview)
        list_sb.grid(row=0, column=1, sticky="ns")
        self.icon_list.configure(yscrollcommand=list_sb.set)
        self.icon_list.bind("<<ListboxSelect>>", self._on_icon_select)

        box = tk.Frame(self.preview_row, width=PREVIEW_BOX_VSCODE + 20, height=PREVIEW_BOX_VSCODE + 20)
        box.grid(row=0, column=2, padx=(10, 0))
        box.grid_propagate(False)
        self.vscode_preview = ttk.Label(
            box, text="选择左侧文件\n预览图标", anchor="center", justify="center", foreground="gray"
        )
        self.vscode_preview.place(relx=0.5, rely=0.5, anchor="center")

        vscode_actions = ttk.Frame(lf1)
        vscode_actions.grid(row=4, column=0, columnspan=4, pady=(0, 10))
        self.preview_toggle_btn = ttk.Button(
            vscode_actions, text="展开图标预览", command=self._toggle_icon_preview
        )
        self.preview_toggle_btn.pack(side="left")
        btn1 = accent_button(
            vscode_actions,
            "替换 VSCode 图标",
            lambda: self._run_action(self._do_replace_vscode),
            "#005cc5",
            "#004a9e",
        )
        btn1.pack(side="left", padx=(8, 0))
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

        btn2 = accent_button(
            lf2,
            "替换 HTML 图标",
            lambda: self._run_action(self._do_replace_html),
            "#005cc5",
            "#004a9e",
        )
        btn2.grid(row=3, column=0, columnspan=5, pady=(0, 10))
        self.action_buttons.append(btn2)

        lf3 = ttk.LabelFrame(frame, text=" 3. 自定义资源替换（配置模板） ")
        lf3.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        lf3.columnconfigure(1, weight=1)
        lf3.rowconfigure(1, weight=1)

        ttk.Label(lf3, text="配置文件：").grid(row=0, column=0, sticky="e", padx=(8, 4), pady=4)
        self.config_var = tk.StringVar()
        ttk.Entry(lf3, textvariable=self.config_var).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(lf3, text="浏览…", command=self._browse_config).grid(row=0, column=2, padx=4, pady=4)
        self.config_check = ttk.Label(lf3, text="", foreground="gray")
        self.config_check.grid(row=0, column=3, sticky="w", padx=(0, 8))

        config_row = ttk.Frame(lf3)
        config_row.grid(row=1, column=0, columnspan=4, sticky="nsew", padx=8, pady=(0, 4))
        config_row.columnconfigure(1, weight=1)
        config_row.rowconfigure(0, weight=1)
        list_frame = ttk.Frame(config_row)
        list_frame.grid(row=0, column=0, sticky="ns")
        self.config_list = tk.Listbox(
            list_frame, height=5, width=28, selectmode="extended", exportselection=False
        )
        self.config_list.pack(side="left", fill="both", expand=True)
        config_sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.config_list.yview)
        config_sb.pack(side="left", fill="y")
        self.config_list.configure(yscrollcommand=config_sb.set)
        self.config_list.bind("<<ListboxSelect>>", self._on_config_select)
        self._config_paths = []

        self.config_preview = scrolledtext.ScrolledText(
            config_row, height=5, state="disabled", wrap="word", font=("Consolas", 9)
        )
        self.config_preview.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.config_preview.tag_configure("preview_type", foreground="#005cc5", font=("Consolas", 9, "bold"))
        self.config_preview.tag_configure("preview_action", foreground="#b26a00")
        self.config_preview.tag_configure("preview_index", foreground="#6f42c1")
        self.config_preview.tag_configure("preview_desc", foreground="gray")
        self.config_preview.tag_configure("preview_ok", foreground="green")
        self.config_preview.tag_configure("preview_error", foreground="#b3261e")
        self.config_preview.tag_configure("preview_header", foreground="#1f3a93", font=("Consolas", 9, "bold"))
        self.config_preview.tag_configure("preview_resname", foreground="#c2185b")
        self.config_preview.tag_configure("preview_source", foreground="#0f7b6c")
        self.config_preview.tag_raise("preview_action")
        self.config_preview.tag_raise("preview_header")
        apply_selection_style(self.config_preview)

        config_btns = ttk.Frame(lf3)
        config_btns.grid(row=2, column=0, columnspan=4, pady=(0, 8))
        ttk.Button(config_btns, text="添加配置…", command=self._add_to_whitelist).pack(side="left")
        ttk.Button(config_btns, text="移出白名单", command=self._remove_from_whitelist).pack(side="left", padx=(6, 0))
        ttk.Button(config_btns, text="刷新白名单", command=self._refresh_config_list).pack(side="left", padx=(6, 0))
        ttk.Button(config_btns, text="打开配置目录", command=self._open_configs_dir).pack(side="left", padx=(6, 0))
        btn3 = accent_button(
            config_btns,
            "执行所选配置",
            lambda: self._run_action(self._do_apply_selected),
            "#2e7d32",
            "#1b5e20",
        )
        btn3.pack(side="left", padx=(6, 0))
        self.action_buttons.append(btn3)
        btn_all_cfg = accent_button(
            config_btns,
            "一键执行白名单全部",
            lambda: self._run_action(self._do_apply_all_configs),
            "#1b5e20",
            "#12421a",
        )
        btn_all_cfg.pack(side="left", padx=(6, 0))
        self.action_buttons.append(btn_all_cfg)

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

        self._icon_preview_visible = True
        self._set_icon_preview_visible(False)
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

    def _toggle_icon_preview(self):
        self._set_icon_preview_visible(not self._icon_preview_visible)

    def _set_icon_preview_visible(self, visible: bool):
        self._icon_preview_visible = visible
        if visible:
            self.preview_row.grid()
            self.preview_toggle_btn.configure(text="收起图标预览")
        else:
            self.preview_row.grid_remove()
            self.preview_toggle_btn.configure(text="展开图标预览")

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

    def _selected_config_paths(self):
        paths = getattr(self, "_config_paths", [])
        return [paths[i] for i in self.config_list.curselection() if 0 <= i < len(paths)]

    def _on_config_select(self, _event=None):
        selected = self._selected_config_paths()
        if selected:
            self.config_var.set(str(selected[0]))
        self._update_config_display()

    def _select_config_in_list(self, path: str):
        chosen = os.path.normpath(path)
        self.config_list.selection_clear(0, "end")
        for idx, p in enumerate(getattr(self, "_config_paths", [])):
            try:
                same = os.path.samefile(p, chosen)
            except OSError:
                same = str(p).lower() == chosen.lower()
            if same:
                self.config_list.selection_set(idx)
                self.config_list.see(idx)
                break
        self._update_config_display()

    def _whitelist_display_name(self, path: Path):
        try:
            return str(path.resolve().relative_to(CONFIGS_DIR.resolve()))
        except (OSError, ValueError):
            return str(path)

    def _load_whitelist(self):
        if not WHITELIST_PATH.is_file():
            return []
        try:
            data = json.loads(WHITELIST_PATH.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            log.error("读取白名单失败：%s", exc)
            messagebox.showerror(
                "白名单读取失败", f"{WHITELIST_PATH}\n\n{exc}", parent=self.root
            )
            return []
        if not isinstance(data, list):
            log.error("白名单格式错误（应为 JSON 数组）：%s", WHITELIST_PATH)
            messagebox.showerror(
                "白名单格式错误", f"应为 JSON 字符串数组：\n{WHITELIST_PATH}", parent=self.root
            )
            return []
        paths, seen = [], set()
        for entry in data:
            if not isinstance(entry, str) or not entry.strip():
                continue
            p = Path(os.path.expandvars(os.path.expanduser(entry.strip())))
            if not p.is_absolute():
                p = CONFIGS_DIR / p
            try:
                key = str(p.resolve()).lower()
            except OSError:
                key = str(p).lower()
            if key in seen:
                continue
            seen.add(key)
            if not p.is_file():
                log.warning("白名单中的配置不存在，已忽略：%s", p)
                continue
            paths.append(p)
        return paths

    def _save_whitelist(self, paths):
        entries = []
        for p in paths:
            try:
                rel = p.resolve().relative_to(CONFIGS_DIR.resolve())
                entries.append(rel.as_posix())
            except (OSError, ValueError):
                entries.append(str(p))
        try:
            CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
            tmp = WHITELIST_PATH.with_name(WHITELIST_PATH.name + ".tmp")
            tmp.write_text(
                json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            os.replace(tmp, WHITELIST_PATH)
        except OSError as exc:
            log.error("保存白名单失败：%s", exc)
            messagebox.showerror("保存失败", f"无法保存白名单：{exc}", parent=self.root)

    def _refresh_config_list(self):
        old_paths = getattr(self, "_config_paths", [])
        old_selected = {
            str(old_paths[i])
            for i in self.config_list.curselection()
            if 0 <= i < len(old_paths)
        }
        paths = self._load_whitelist()
        self._config_paths = paths
        self.config_list.delete(0, "end")
        for p in paths:
            self.config_list.insert("end", self._whitelist_display_name(p))
        indices = [i for i, p in enumerate(paths) if str(p) in old_selected]
        if not indices and paths:
            indices = [0]
        for i in indices:
            self.config_list.selection_set(i)
        if indices:
            self.config_var.set(str(paths[indices[0]]))
        self._update_config_display()

    def _add_to_whitelist(self):
        initial = str(CONFIGS_DIR) if CONFIGS_DIR.is_dir() else str(PROJECT_DIR)
        chosen = filedialog.askopenfilenames(
            initialdir=initial,
            filetypes=[("JSON 配置", "*.json"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if not chosen:
            return
        paths = self._load_whitelist()
        seen = set()
        for p in paths:
            try:
                seen.add(str(p.resolve()).lower())
            except OSError:
                seen.add(str(p).lower())
        added = []
        for raw in chosen:
            p = Path(os.path.normpath(raw))
            if not p.is_file():
                continue
            try:
                key = str(p.resolve()).lower()
            except OSError:
                key = str(p).lower()
            if key in seen:
                continue
            seen.add(key)
            paths.append(p)
            added.append(p)
        if not added:
            messagebox.showinfo("未添加", "所选配置已在白名单中。", parent=self.root)
            return
        self._save_whitelist(paths)
        log.info("已加入白名单：%s", "，".join(self._whitelist_display_name(p) for p in added))
        self._refresh_config_list()

    def _remove_from_whitelist(self):
        selected = self._selected_config_paths()
        if not selected:
            messagebox.showinfo("未选择", "请先在列表中选择要移出的配置。", parent=self.root)
            return
        remove_keys = set()
        for p in selected:
            try:
                remove_keys.add(str(p.resolve()).lower())
            except OSError:
                remove_keys.add(str(p).lower())
        all_paths = self._load_whitelist()
        remaining = []
        for p in all_paths:
            try:
                key = str(p.resolve()).lower()
            except OSError:
                key = str(p).lower()
            if key not in remove_keys:
                remaining.append(p)
        self._save_whitelist(remaining)
        log.info("已移出白名单：%d 个配置", len(all_paths) - len(remaining))
        self._refresh_config_list()

    def _update_config_display(self, log_result=False):
        selected = self._selected_config_paths()
        if len(selected) > 1:
            total = 0
            lines = [f"已选择 {len(selected)} 个配置："]
            errors = []
            for p in selected:
                try:
                    cfg = load_resource_config(str(p))
                    total += len(cfg["tasks"])
                    lines.append(f"- {p.name}：{len(cfg['tasks'])} 个任务")
                except ActionError as exc:
                    errors.append(f"{p.name}：{exc}")
            if errors:
                self._set_check(self.config_check, "bad", f"✘ {len(errors)} 个配置无效")
                lines.append("")
                lines.extend(errors[:5])
            else:
                self._set_check(
                    self.config_check, "ok", f"✔ 已选 {len(selected)} 个（共 {total} 个任务）"
                )
            self._set_config_preview("\n".join(lines))
            if log_result:
                log.info("已选择 %d 个配置，共 %d 个任务", len(selected), total)
            return

        raw = self.config_var.get().strip()
        if not raw:
            self._set_check(self.config_check, "none", "—")
            self._set_config_preview("未选择配置文件。可在 configs 目录放置 JSON 配置，或点击「浏览…」。")
            return
        try:
            config = load_resource_config(raw)
        except ActionError as exc:
            self._set_check(self.config_check, "bad", "✘ 配置无效")
            self._set_config_preview(str(exc), error=True)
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
            elif task["kind"] == "text":
                lines.append(
                    f"{idx}. [text] ← {len(task['replacements'])} 条替换 → {task['target']}{extra}"
                )
            else:
                lines.append(f"{idx}. [{task['kind']}] ← {task['source']} → {task['target']}{extra}")
        self._set_config_preview("\n".join(lines))
        if log_result:
            log.info("配置「%s」校验通过：%d 个任务", config["name"], len(config["tasks"]))

    def _set_config_preview(self, text: str, error: bool = False):
        self.config_preview.configure(state="normal")
        self.config_preview.delete("1.0", "end")
        self.config_preview.insert("1.0", text)
        for tag in (
            "preview_type",
            "preview_action",
            "preview_index",
            "preview_desc",
            "preview_ok",
            "preview_error",
            "preview_header",
            "preview_resname",
            "preview_source",
        ):
            self.config_preview.tag_remove(tag, "1.0", "end")
        if error:
            self.config_preview.tag_add("preview_error", "1.0", "end")
        else:
            patterns = (
                (
                    "preview_type",
                    r"\[(?!(?:addoverwrite|addskip|add|modify)\])[^\[\]\n]+\]",
                    0,
                ),
                ("preview_action", r"\[(?:addoverwrite|addskip|add|modify)\]", 0),
                ("preview_index", r"(?m)^\d+\.", 0),
                ("preview_desc", r"（[^（）\n]*）", 0),
                (
                    "preview_resname",
                    r"(?m)^\d+\.\s*\[[^\[\]\n]+\]\s*([^\s←]+?)(?=\s*\[|\s*←)",
                    1,
                ),
                ("preview_source", r"←\s*(.+?)\s*→", 1),
            )
            for tag, pattern, group in patterns:
                for match in re.finditer(pattern, text):
                    if group and match.start(group) < 0:
                        continue
                    start = match.start(group) if group else match.start()
                    end = match.end(group) if group else match.end()
                    self.config_preview.tag_add(tag, f"1.0+{start}c", f"1.0+{end}c")
            for mark, tag in (("✔", "preview_ok"), ("✘", "preview_error")):
                for match in re.finditer(mark, text):
                    self.config_preview.tag_add(
                        tag, f"1.0+{match.start()}c", f"1.0+{match.end()}c"
                    )
            first_line = text.split("\n", 1)[0]
            if first_line and not re.match(r"^\d+\.", first_line):
                self.config_preview.tag_add(
                    "preview_header", "1.0", f"1.0+{len(first_line)}c"
                )
        self.config_preview.configure(state="disabled")

    def _browse_config(self):
        initial = str(CONFIGS_DIR) if CONFIGS_DIR.is_dir() else str(PROJECT_DIR)
        chosen = filedialog.askopenfilename(
            initialdir=initial,
            filetypes=[("JSON 配置", "*.json"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if chosen:
            chosen = os.path.normpath(chosen)
            self.config_var.set(chosen)
            self._select_config_in_list(chosen)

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
        apply_selection_style(self.log_text)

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

    def _warm_up_result_dialog(self):
        try:
            ResultDialog(self.root, "ok", "预热", "预热", show=False).destroy()
        except Exception:
            pass

    def _show_result(self, level, title, message):
        dialog = ResultDialog(self.root, level, title, message)
        self.root.wait_window(dialog)

    def _set_action_buttons_state(self, disabled: bool):
        for btn in self.action_buttons:
            if isinstance(btn, ttk.Button):
                btn.state(["disabled"] if disabled else ["!disabled"])
            else:
                btn.configure(state="disabled" if disabled else "normal")

    def _run_action(self, func):
        if self.busy:
            return
        self.busy = True
        self.root.config(cursor="watch")
        self._set_action_buttons_state(True)
        self.root.update_idletasks()
        try:
            func()
        finally:
            self.busy = False
            self.root.config(cursor="")
            self._set_action_buttons_state(False)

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
            self._show_result("fail", "无法执行", str(exc))
            return
        except Exception as exc:
            log.exception("替换 VSCode 图标时发生未预期错误")
            self._show_result("fail", "发生错误", f"未预期错误：{exc}\n详见日志页面。")
            return
        if level == "skip":
            self._show_result("ok", "无需替换", msg)
        elif level == "warn":
            self._show_result("warn", "部分文件替换失败", msg)
        else:
            self._show_result("ok", "替换完成", msg)

    def _do_replace_html(self):
        try:
            _, msg = self._apply_html_icon()
        except ActionError as exc:
            log.error("%s", exc)
            self._show_result("fail", "无法执行", str(exc))
            return
        except Exception as exc:
            log.exception("替换 HTML 图标时发生未预期错误")
            self._show_result("fail", "发生错误", f"未预期错误：{exc}\n详见日志页面。")
            return
        self._show_result("ok", "替换完成", msg)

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
            self._show_result("warn", "一键替换完成（含失败项）", text + "\n\n详情见日志页面。")
        else:
            self._show_result("ok", "一键替换完成", text)

    def _do_apply_selected(self):
        selected = [str(p) for p in self._selected_config_paths()]
        if not selected:
            path = self.config_var.get().strip()
            if not path:
                messagebox.showwarning(
                    "未选择配置",
                    "请先在列表中选择配置文件，或在输入框中填写配置路径。",
                    parent=self.root,
                )
                return
            selected = [path]
        self._apply_multiple_configs(selected)

    def _do_apply_all_configs(self):
        paths = [str(p) for p in self._load_whitelist()]
        if not paths:
            messagebox.showinfo(
                "白名单为空",
                f"白名单为空。请点「添加配置…」把要执行的配置加入白名单。\n\n白名单文件：\n{WHITELIST_PATH}",
                parent=self.root,
            )
            return
        self._apply_multiple_configs(paths)

    def _apply_multiple_configs(self, paths):
        if len(paths) == 1:
            try:
                level, msg = apply_resource_config(paths[0])
            except ActionError as exc:
                log.error("%s", exc)
                self._show_result("fail", "无法执行", str(exc))
                return
            except Exception as exc:
                log.exception("执行资源替换配置时发生未预期错误")
                self._show_result("fail", "发生错误", f"未预期错误：{exc}\n详见日志页面。")
                return
            if level == "warn":
                self._show_result("warn", "配置执行完成（含失败/警告项）", msg)
            else:
                self._show_result("ok", "配置执行完成", msg)
            return

        names = "\n".join(f"  - {Path(p).name}" for p in paths[:10])
        if len(paths) > 10:
            names += f"\n  …共 {len(paths)} 个"
        if not messagebox.askyesno(
            "确认执行",
            f"将依次执行 {len(paths)} 个配置：\n{names}\n\n是否继续？",
            parent=self.root,
        ):
            return

        parts = []
        had_fail = False
        for path in paths:
            name = Path(path).name
            try:
                level, msg = apply_resource_config(path)
                if level == "warn":
                    had_fail = True
                first = msg.splitlines()[0] if msg else ""
                parts.append(f"【{name}】{first}")
            except ActionError as exc:
                had_fail = True
                log.error("[配置 %s] %s", name, exc)
                parts.append(f"【{name}】失败：{exc}")
            except Exception as exc:
                had_fail = True
                log.exception("[配置 %s] 未预期错误", name)
                parts.append(f"【{name}】失败：未预期错误：{exc}（见日志）")

        text = "\n".join(parts)
        if had_fail:
            self._show_result("warn", "配置执行完成（含失败/警告项）", text + "\n\n详情见日志页面。")
        else:
            self._show_result("ok", "配置执行完成", text)

    # ---------- 全局异常兜底 ----------

    def _on_callback_error(self, exc_type, exc_value, tb):
        report_unhandled(self.root, exc_type, exc_value, tb)

    def run(self):
        self.root.mainloop()
