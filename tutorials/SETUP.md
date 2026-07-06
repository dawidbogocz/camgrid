# Setup Guide

## Prerequisites

- **Python 3.9+** — check with `python --version` (Windows) or `python3 --version` (Linux/macOS)
- **pip** — Python package manager (comes with Python)
- **VLC media player** — **required.** Download from [videolan.org/vlc](https://www.videolan.org/vlc/) and install it.
  - The app uses VLC's engine to decode and render video. No VLC = no video.
  - On Windows, VLC is auto-detected from `C:\Program Files\VideoLAN\VLC\`

## 1. Download the project

```bash
git clone https://github.com/dawidbogocz/camgrid.git
cd camgrid
```

Or download the ZIP from GitHub and extract it.

## 2. Create a virtual environment (recommended)

**Linux/macOS:**
```bash
python3 -m venv venv
source venv/bin/activate
```

**Windows (Command Prompt):**
```cmd
python -m venv venv
venv\Scripts\activate
```

**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

You should see `(venv)` appear in your terminal prompt.

## 3. Install dependencies

```bash
pip install -r requirements.txt
```

This installs:
- **PySide6** — the GUI framework (Qt6 for Python)
- **python-vlc** — Python bindings for VLC
- **PyMySQL** — Pure-Python MySQL client (no C extensions, no PyInstaller issues)

## 4. Camera source setup

Choose one of two modes:

### Option A: MySQL database (recommended for production)

Camera URLs are stored in MySQL and never touch the filesystem. Credentials are hardcoded in `src/database.py`, which is compiled into the .exe.

```bash
cp src/database.example.py src/database.py
```

Then edit `src/database.py`:

- Set your MySQL host, port, user, password, and database
- Adjust the SQL query to match your schema (the example joins `cam_players` and `kamery` tables)
- The query receives the machine's hostname as a `%s` parameter

The app runs **without any config.json** — it connects to MySQL, loads cameras, and auto-creates a position-only config in `Documents/CameraGrid/` on first layout change.

### Option B: Local config file (development)

```bash
cp config.example.json config.json
```

Edit `config.json` with your camera URLs. See [CUSTOMIZATION.md](CUSTOMIZATION.md) for the full schema.

## 5. Run the app

```bash
python -m src.main
```

The app opens maximized with your cameras in a free-form layout. Drag cameras by the title bar, resize from edges, and they snap together like Windows windows.

### First-time test (local config mode)

```json
{
  "title": "Test",
  "cameras": [
    {
      "name": "Test Stream",
      "url": "rtsp://your-camera-ip:554/stream1",
      "protocol": "rtsp"
    }
  ]
}
```

## 6. Build a standalone .exe

To distribute to other computers without requiring Python:

```powershell
pip install pyinstaller
pyinstaller --onefile --windowed --name "CameraGrid" run.py
```

**Important:** Use `run.py` (not `src/main.py`) as the entry point. The thin `run.py` wrapper at the project root ensures PyInstaller correctly traces all `src/` package modules.

**No hidden imports needed** — all dependencies (PySide6, PyMySQL, python-vlc) are imported at module level and auto-traced by PyInstaller.

The executable will be in the `dist/` folder.

### Deployment checklist per PC (DB mode)

1. Install VLC (one-time, 5 minutes)
2. Drop `CameraGrid.exe` in a folder
3. Double-click — no config.json needed, cameras come from MySQL

### Deployment checklist per PC (local config mode)

1. Install VLC (one-time, 5 minutes)
2. Drop `CameraGrid.exe` + `config.json` in a folder
3. Double-click `CameraGrid.exe`

## 7. Testing with local video files

VLC can also play local files — just point to an MP4/AVI on disk:

```json
{
  "name": "Local Test",
  "url": "C:\\Users\\user\\Videos\\test.mp4",
  "protocol": "http"
}
```