"""图标预览：ico/png → tkinter PhotoImage（依赖 Pillow，缺失时优雅降级）。"""

from pathlib import Path

try:
    from PIL import Image, ImageTk

    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False


def load_icon_photo(path: Path, box: int):
    """加载 ico/png 为 PhotoImage，等比缩放到 box 像素内（只缩不放）。

    失败抛异常（缺 Pillow / 文件损坏 / 格式不支持），由调用方决定如何展示。
    """
    if not PIL_AVAILABLE:
        raise RuntimeError("未安装 Pillow，无法预览（pip install pillow 可启用）")
    img = Image.open(path)
    img.load()
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    w, h = img.size
    scale = min(box / w, box / h, 1.0)
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    return ImageTk.PhotoImage(img)
