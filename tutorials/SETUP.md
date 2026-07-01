# Setup Guide

## Prerequisites

- **Python 3.9+** — check with `python --version` on Windows or `python3 --version` on Linux
- **pip** — Python package manager (comes with Python)
- **Git** (optional, for cloning)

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
- **opencv-python** — video stream reading (RTSP, HTTP, MJPEG)

## 4. Create your config file

```bash
cp config.example.json config.json
```

Now edit `config.json` with your actual camera URLs. See [CUSTOMIZATION.md](CUSTOMIZATION.md) for details.

## 5. Run the app

```bash
python -m src.main
```

### First-time test with built-in test stream

To verify it works without real cameras, use a public test stream:

```json
{
  "title": "Test Cameras",
  "layout": "2x2",
  "fps": 15,
  "cameras": [
    {
      "name": "Test Stream 1",
      "url": "rtsp://rtsp.stream/pattern",
      "protocol": "rtsp"
    },
    {
      "name": "Test Stream 2",
      "url": "http://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4",
      "protocol": "http"
    }
  ]
}
```

> **Note:** Public test RTSP streams may not always be available. If one doesn't work, try searching for "public rtsp test stream" or use local file paths for testing (see below).

## 6. Build a standalone .exe (Windows) / binary (Linux)

To distribute to other computers without requiring Python:

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --add-data "config.example.json:." --name "CameraGrid" src/main.py
```

The executable will be in the `dist/` folder. Copy it + your `config.json` to any PC.

**Multi-PC deployment:**
1. Build the .exe once
2. On each PC, place:
   - `CameraGrid.exe`
   - `config.json` (with that PC's specific camera URLs and grid layout)

## 7. Testing with local video files (no cameras needed)

If you don't have cameras yet, you can test with local video files:

```json
{
  "title": "Local Test",
  "layout": "2x2",
  "fps": 30,
  "cameras": [
    {
      "name": "Sample Video 1",
      "url": "/home/user/videos/test1.mp4",
      "protocol": "http"
    },
    {
      "name": "Sample Video 2",
      "url": "C:\\Users\\user\\Videos\\test2.mp4",
      "protocol": "http"
    }
  ]
}
```

OpenCV reads local files too — just point to MP4/AVI files on disk.
