# 去他妈的微软式图标

## 一款用于替换图标的脚本

## 界面预览

![主界面](screenshots/gui-main.png)

三个功能区：替换 VSCode 图标、替换 HTML 文件图标、自定义资源替换（配置白名单 + 任务预览 + 一键执行）。
详细用法、配置 schema 与维护说明见 [MAINTENANCE.md](MAINTENANCE.md)。

### 1. 替换 VSCode 图标

用来替换的图标位置 `E:\备份文件\vsc 图标`

被替换的图标位置 `E:\Microsoft VS Code\Code.VisualElementsManifest.xml`里可以读取到win图标的资源位置`<软件安装目录>\resources\app\resources\win32`

#### 替换方式：直接复制所有图标文件然后覆盖



### 2. 替换 `.html` 文件的图标（目前由edge管控）

替换图标为 `C:\Users\Administrator\Pictures\icons\ICO\mimetypes\application-vnd.flatpak.ico`

顺便把文件描述改为 `HTML 文档`

### 3. **自定义资源替换 + 简单文件图标替换（配置模板）**：读取 `configs/*.json`。
资源任务调用外部的「图标杀手.exe」（Resource Hacker 5.2.8）批量替换 exe/dll 内嵌资源（图标组 ICONGROUP、位图 BITMAP 等）；简单任务只需 `dist` + `source`，支持单文件覆盖（type=file）和整目录图标覆盖（type=dir）。每个目标先备份，写入后尽量回读校验。