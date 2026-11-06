"""集中管理所有路径与常量。改默认值优先来这里。"""

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
BACKUP_ROOT = PROJECT_DIR / "backup"
LOG_DIR = PROJECT_DIR / "logs"

DEFAULT_ICON_SRC = r"E:\备份文件\vsc 图标"
DEFAULT_VSCODE_DIR = r"E:\Microsoft VS Code"
DEFAULT_HTML_ICO = r"C:\Users\Administrator\Pictures\icons\ICO\mimetypes\application-vnd.flatpak.ico"

RESHACK_PATH = r"E:\Misc\小程序合集\图标杀手.exe"
CONFIGS_DIR = PROJECT_DIR / "configs"
WHITELIST_PATH = CONFIGS_DIR / "whitelist.json"

PS_EXE = "pwsh"
PS_UTF8_CORE = r"C:\Users\Administrator\bin\ai-cli-utf8-core.ps1"

MANIFEST_NAME = "Code.VisualElementsManifest.xml"
QUICK_CHECK_FILE = "default.ico"
HTML_TYPE_NAME = "HTML 文档"
ICON_SUFFIXES = (".ico", ".png")
PREVIEW_BOX_VSCODE = 96
PREVIEW_BOX_HTML = 64
