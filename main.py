"""去他妈的微软式图标 —— 入口脚本。

用法：
    python main.py                       打开图形界面（未提权会先弹窗询问，同意后以管理员重启）
    python main.py all                   命令行一键全部替换（VSCode + HTML，自动请求 UAC）
    python main.py config <配置文件>     按 JSON 配置模板批量替换软件资源（图标/位图等）

核心模块位于 app/ 包；代码结构与维护说明见 MAINTENANCE.md，原始需求记录见 README.md。
"""

import sys

import tkinter as tk
from tkinter import messagebox

from app.winutils import is_admin, relaunch_as_admin


def main():
    if len(sys.argv) > 1:
        from app import cli

        sys.exit(cli.cli_main(sys.argv[1:]))

    root = tk.Tk()
    root.withdraw()

    if not is_admin():
        if messagebox.askyesno(
            "需要管理员权限",
            "本工具需要写入 VSCode 安装目录与系统注册表（HKLM）。\n\n是否以管理员身份重新启动？",
            parent=root,
        ):
            if relaunch_as_admin():
                root.destroy()
                return
            messagebox.showwarning(
                "未提权",
                "提权未成功或已取消，将按普通权限继续运行，部分操作可能失败。",
                parent=root,
            )

    # GUI 与 PIL 等重模块延迟到提权询问之后再导入，首个提示能更快出现
    from app.applog import log
    from app.gui import App, report_unhandled

    def _hook(exc_type, exc_value, tb):
        report_unhandled(root, exc_type, exc_value, tb)

    sys.excepthook = _hook

    app = App(root, no_admin=not is_admin())
    try:
        app.run()
    except Exception:
        log.exception("主循环异常退出")
        raise


if __name__ == "__main__":
    main()
