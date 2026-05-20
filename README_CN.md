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

---

## 项目结构

```
cybervision/
├── main.py                  # 入口 — 初始化 DPI 感知并启动 GUI
├── translations.py          # 界面字符串翻译（中文 / 英文）
├── settings.json            # 用户设置持久化（当前规则文件、语言）
├── profiles/                # 规则集文件（JSON）
└── cybervision/             # 主包
    ├── __init__.py
    ├── deps.py              # 第三方库统一导入（cv2、mss、pynput、Pillow）；
    │                        #   缺少任意依赖时弹窗提示并退出
    ├── constants.py         # 键盘/鼠标映射表、parse_key()、parse_mouse()，
    │                        #   以及应用配置路径（_APP_DIR、_PROFILES_DIR 等）
    ├── models.py            # Rule 数据类 — 字段定义及 to_dict() / from_dict()
    ├── scanner.py           # Scanner 后台线程 — 截图 → 模板匹配 → 触发按键/点击
    ├── dpi.py               # Windows DPI 感知工具函数
    └── app.py               # App 类 — 完整 Tkinter GUI（菜单、面板、规则管理等）
```

| 模块 | 职责 |
|---|---|
| `main.py` | 调用 `_enable_dpi_awareness()`，创建 `tk.Tk` 根窗口，启动 `App` |
| `cybervision/deps.py` | 统一导入所有第三方库；缺包时弹出 GUI 错误提示并退出 |
| `cybervision/constants.py` | `_KEY_MAP`、`_MOUSE_MAP`、`parse_key()`、`parse_mouse()` 及所有路径常量 |
| `cybervision/models.py` | `Rule` 数据类，包含 JSON 序列化/反序列化方法 |
| `cybervision/scanner.py` | 守护线程：抓取屏幕帧，执行 `cv2.matchTemplate`，触发动作 |
| `cybervision/dpi.py` | `_enable_dpi_awareness()` 和 `_get_dpi_scale()`，确保 HiDPI 下清晰渲染 |
| `cybervision/app.py` | 完整 GUI：工具栏、规则列表、规则编辑器、日志面板、规则文件与全局快捷键管理 |
