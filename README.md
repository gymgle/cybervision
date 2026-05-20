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
