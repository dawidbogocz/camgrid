# Camera Grid

A lightweight desktop app that displays multiple IP camera feeds in a draggable, resizable layout. Works with RTSP and HTTP camera streams on Windows, Linux, and macOS.

No cloud, no subscriptions, no web server — just a native app with VLC-powered video rendering.

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![PySide6](https://img.shields.io/badge/GUI-PySide6-41cd52)
![VLC](https://img.shields.io/badge/Video-VLC-orange)

---

## Features

- **Free-form camera layout** — Drag cameras anywhere, resize from any edge, they snap face-to-face like Windows windows
- **RTSP & HTTP streams** — Supports RTSP (TCP) and HTTP/HTTPS streams
- **Native VLC rendering** — VLC handles decoding and rendering in C/C++ with hardware acceleration. Smooth, like OBS.
- **Auto-reconnect** — VLC reconnects automatically if the stream drops
- **Responsive scaling** — Layout scales proportionally when you resize the window
- **Auto-save** — Camera positions are saved automatically as you move them
- **Dual camera source** — Cameras from MySQL database (hardcoded credentials, compiled into .exe) or from `config.json`
- **Standalone binary** — Package with PyInstaller for deployment

## Quick start

### Prerequisites
- **VLC media player** must be installed ([videolan.org/vlc](https://www.videolan.org/vlc/))

### Setup with MySQL database (recommended for production)

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Create database.py from the example template
cp src/database.example.py src/database.py
# Edit src/database.py with your MySQL credentials and query

python -m src.main
```

### Setup with local config file (development)

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp config.example.json config.json
# Edit config.json with your camera URLs

python -m src.main
```

See [tutorials/SETUP.md](tutorials/SETUP.md) for detailed setup.

## Usage

| Action | How |
|--------|-----|
| Move a camera | Drag by the green title bar |
| Resize a camera | Drag any edge or corner |
| Snap to edge | Drag near another camera — edges snap face-to-face |
| Toggle camera on/off | Click the green ON/OFF button in the camera title bar |
| Add a camera (config mode) | Click "+ Add Camera" in the toolbar |
| Exit | Close the window — layout auto-saves |

## Architecture

```
camgrid/
├── run.py                # Entry point (PyInstaller builds from this)
├── src/
│   ├── main.py           # Window setup, toolbar, camera source selection
│   ├── config.py         # JSON config loader with validation + fallback
│   ├── database.py       # MySQL camera source (gitignored, real creds)
│   ├── database.example.py  # Template — copy to database.py and edit
│   ├── camera_widget.py  # VLC-powered camera widget with drag/resize/snap
│   └── camera_view.py    # Canvas that holds and manages all camera widgets
├── tutorials/
│   ├── SETUP.md           # Installation and testing guide
│   └── CUSTOMIZATION.md   # Config format, cameras, troubleshooting
├── config.example.json    # Example config for dev/local mode
├── requirements.txt       # Python dependencies
└── README.md
```

### Camera source priority

The app checks sources in this order:

1. **`src/database.py`** — If this file exists (with real credentials), cameras are loaded from MySQL. URLs never leave the compiled .exe.
2. **`config.json` `cameras` list** — Fallback for development or when no database is configured.

If neither has cameras, the app exits with a clear error message.

### Video pipeline

```
Camera (RTSP/HTTP)  ──>  VLC engine (C/C++, HW accelerated)
                                │
                         CameraWidget (Qt native window)
                                │
                         CameraView (canvas with snapping)
```

VLC renders directly into the Qt widget via native window handle — no Python frame processing, no QPainter, no frame copies.

## Deployment to multiple PCs

1. Install VLC on each PC (one-time)
2. Create `src/database.py` on the build machine with hardcoded credentials
3. Build the binary:
   ```powershell
   pip install pyinstaller
   pyinstaller --onefile --windowed --name CameraGrid run.py
   ```
   No hidden imports needed — PyMySQL is 100% pure Python, auto-traced by PyInstaller.
4. Copy `CameraGrid.exe` to each PC's folder
5. Run — no config.json needed, no Python, no extra dependencies

**Note:** In DB mode, the .exe stores camera positions in `Documents/CameraGrid/config.json` (auto-created on first layout change). No URLs ever touch the config file.

## License

MIT