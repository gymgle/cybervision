# CyberVision

A lightweight Windows tool that watches the screen for image matches and automatically triggers keyboard or mouse actions.

## Requirements

- Python 3.9+
- Dependencies listed in `requirements.txt`

```bash
pip install -r requirements.txt
```

## Run

```bash
python main.py
```

---

## Build a Windows Executable (PyInstaller)

### 1. Install PyInstaller

```bash
pip install pyinstaller
```

### 2. One-command build (recommended)

```bash
pyinstaller --onefile --windowed --noupx --icon=icon.ico --name="CyberVision" --add-data "icon.ico;." main.py
```

| Flag | Description |
|---|---|
| `--onefile` | Bundle everything into a single `.exe` |
| `--windowed` | Suppress the console window (required for GUI apps) |
| `--noupx` | Disable UPX compression to avoid antivirus false positives |
| `--icon=icon.ico` | Set the exe icon shown in Explorer |
| `--add-data "icon.ico;."` | Embed `icon.ico` so window/dialog icons work at runtime |
| `--name="CyberVision"` | Output file name |

The executable will be placed at:

```
dist/CyberVision.exe
```

### 3. Include config files and the profiles directory

To bundle the `profiles/` directory and `settings.json` so the app has a default config on first run:

```bash
pyinstaller --onefile --windowed --noupx --icon=icon.ico --name="CyberVision" ^
  --add-data "icon.ico;." ^
  --add-data "profiles;profiles" ^
  --add-data "settings.json;." ^
  main.py
```

> **Note:** On Windows, `--add-data` uses a semicolon `;` to separate the source path from the destination path.

### 4. Using a spec file (advanced)

After the first build a `CyberVision.spec` file is generated. You can edit and reuse it directly:

```bash
pyinstaller CyberVision.spec
```

### 5. Clean build artifacts

```bash
rmdir /s /q build dist
del CyberVision.spec
```

---

## Project Structure

```
game-auto/
├── main.py                  # Entry point — initialises DPI awareness and launches the GUI
├── translations.py          # UI string translations (zh / en)
├── settings.json            # Persisted user settings (active profile, language)
├── profiles/                # Rule-set profiles (JSON)
└── cybervision/             # Main package
    ├── __init__.py
    ├── deps.py              # Third-party imports (cv2, mss, pynput, Pillow);
    │                        #   shows a friendly error dialog if any package is missing
    ├── constants.py         # Key/mouse maps, parse_key(), parse_mouse(),
    │                        #   and application config paths (_APP_DIR, _PROFILES_DIR, …)
    ├── models.py            # Rule dataclass — fields, to_dict() / from_dict()
    ├── scanner.py           # Scanner thread — screen capture → template match → key/click
    ├── dpi.py               # Windows DPI-awareness helpers
    └── app.py               # App class — full Tkinter GUI (menus, panels, profile management)
```

| Module | Responsibility |
|---|---|
| `main.py` | Calls `_enable_dpi_awareness()`, creates the `tk.Tk` root, and starts `App` |
| `cybervision/deps.py` | Single import block for all third-party libs; exits with a GUI error on missing deps |
| `cybervision/constants.py` | `_KEY_MAP`, `_MOUSE_MAP`, `parse_key()`, `parse_mouse()`, and all file-path constants |
| `cybervision/models.py` | `Rule` dataclass with JSON serialisation helpers |
| `cybervision/scanner.py` | Daemon thread: grabs screen frames, runs `cv2.matchTemplate`, triggers actions |
| `cybervision/dpi.py` | `_enable_dpi_awareness()` and `_get_dpi_scale()` for crisp rendering on HiDPI displays |
| `cybervision/app.py` | Full GUI: toolbar, rule list, rule editor, log panel, profile & hotkey management |
