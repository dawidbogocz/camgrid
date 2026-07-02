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
- **Per-PC configuration** — Each machine gets its own `config.json` with different cameras
- **Standalone binary** — Package with PyInstaller for deployment

## Quick start

### Prerequisites
- **VLC media player** must be installed ([videolan.org/vlc](https://www.videolan.org/vlc/))

### Setup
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
| Add a camera | Click "+ Add Camera" in the toolbar |
| Fullscreen | Set `"fullscreen": true` in config or press F11 |
| Exit | Close the window — layout auto-saves |

## Architecture

```
camgrid/
├── src/
│   ├── main.py           # Entry point, window setup, toolbar
│   ├── config.py         # JSON config loader with validation
│   ├── camera_widget.py  # VLC-powered camera widget with drag/resize/snap
│   └── camera_view.py    # Canvas that holds and manages all camera widgets
├── tutorials/
│   ├── SETUP.md           # Installation and testing guide
│   └── CUSTOMIZATION.md   # Config format, cameras, troubleshooting
├── config.example.json    # Example config
├── requirements.txt       # Python dependencies
└── README.md
```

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
2. Build the binary: `pyinstaller --onefile --windowed --name CameraGrid src/main.py`
3. Copy `CameraGrid.exe` + your `config.json` to each PC's folder
4. Run — no Python or extra dependencies needed

## License

MIT