# CyberVision 赛博幻视

基于屏幕图像识别自动触发键鼠动作的小工具（Windows）。

## 环境要求

- Python 3.9+
- 依赖包见 `requirements.txt`

```bash
pip install -r requirements.txt
```

## 运行

```bash
python main.py
```

---

## 打包为 Windows 可执行文件（PyInstaller）

### 1. 安装 PyInstaller

```bash
pip install pyinstaller
```

### 2. 一键打包（推荐）

```bash
pyinstaller --onefile --windowed --noupx --icon=icon.ico --name="CyberVision" --add-data "icon.ico;." main.py
```

| 参数 | 说明 |
|---|---|
| `--onefile` | 打包为单个 `.exe` 文件 |
| `--windowed` | 不弹出控制台窗口（GUI 程序必选） |
| `--noupx` | 禁用 UPX 压缩，避免杀毒软件误报 |
| `--icon=icon.ico` | 设置 exe 文件本身的图标（资源管理器显示） |
| `--add-data "icon.ico;."` | 将 `icon.ico` 打包进 exe，运行时窗口/弹窗图标才能生效 |
| `--name="CyberVision"` | 输出文件名 |

打包完成后，可执行文件位于：

```
dist/CyberVision.exe
```

### 3. 包含配置文件和 profiles 目录

如果需要将 `profiles/` 目录和 `settings.json` 一并打包（让程序首次运行即有默认配置），可以使用 `--add-data`：

```bash
pyinstaller --onefile --windowed --noupx --icon=icon.ico --name="CyberVision" ^
  --add-data "icon.ico;." ^
  --add-data "profiles;profiles" ^
  --add-data "settings.json;." ^
  main.py
```

> **注意**：`--add-data` 在 Windows 下使用分号 `;` 分隔源路径和目标路径。

### 4. 使用 spec 文件（高级）

首次打包后会生成 `CyberVision.spec`，可直接修改后复用：

```bash
pyinstaller CyberVision.spec
```

### 5. 清理构建产物

```bash
rmdir /s /q build dist
del CyberVision.spec
```
