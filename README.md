# Camera Grid

A lightweight desktop app that displays multiple IP camera feeds in a configurable grid. Works with RTSP, HTTP, and HTTPS camera streams on Windows, Linux, and macOS.

No cloud, no subscriptions, no web server — each PC runs its own client with its own layout.

![screenshot placeholder](https://img.shields.io/badge/status-stable-brightgreen)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![PySide6](https://img.shields.io/badge/GUI-PySide6-41cd52)

---

## Features

- **Multi-camera grid** — View any number of cameras in a grid (1x1 up to 4x4+)
- **RTSP & HTTP streams** — Supports RTSP (TCP/UDP) and MJPEG/HTTPS streams
- **Auto-reconnect** — Drops and reconnects automatically with exponential backoff
- **Runtime layout switching** — Press 1-4 or click buttons to change grid on the fly
- **Fullscreen mode** — Press F for fullscreen, Escape to exit
- **Per-PC configuration** — Each machine gets its own `config.json` with different cameras and layout
- **Low overhead** — Native Qt6 app, no browser, no shared infrastructure
- **Standalone binary** — Package with PyInstaller for zero-dependency deployment

## Quick start

```bash
# Setup
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Configure
cp config.example.json config.json
# Edit config.json with your camera URLs

# Run
python -m src.main
```

See [tutorials/SETUP.md](tutorials/SETUP.md) for detailed setup and [tutorials/CUSTOMIZATION.md](tutorials/CUSTOMIZATION.md) for config options.

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| `1` | Switch to 1x1 grid |
| `2` | Switch to 2x2 grid |
| `3` | Switch to 3x3 grid |
| `4` | Switch to 4x4 grid |
| `F` | Toggle fullscreen |
| `Escape` | Exit fullscreen |

## Architecture

```
camgrid/
├── src/
│   ├── main.py           # Entry point, window setup, lifecycle
│   ├── config.py         # JSON config loader with validation
│   ├── stream_reader.py  # OpenCV stream reader with auto-reconnect
│   ├── camera_widget.py  # Single camera display (QLabel + name overlay)
│   └── grid_widget.py    # Dynamic grid layout with control bar
├── tutorials/
│   ├── SETUP.md           # Installation and testing guide
│   └── CUSTOMIZATION.md   # Config format, cameras, troubleshooting
├── config.example.json    # Example config with all fields
├── requirements.txt       # Python dependencies
└── README.md
```

### Data flow

```
Camera (RTSP/HTTP)  ──>  StreamReader (threaded)
                                │
                    QTimer pulls latest frame
                                │
                         CameraWidget
                                │
                    Arranged in GridWidget
                                │
                    Displayed in CameraGridWindow
```

## Deployment to multiple PCs

1. Build the binary on one machine: `pyinstaller --onefile --windowed src/main.py --name CameraGrid`
2. On each target PC, place the `.exe` + a `config.json` with that PC's specific cameras and layout
3. Run — no Python or dependencies needed

## License

MIT