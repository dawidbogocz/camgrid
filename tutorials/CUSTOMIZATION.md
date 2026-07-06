# Customization Guide

## Config file

The app reads `config.json` from auto-detected locations (in order):

1. **`CAMGRID_CONFIG`** environment variable — full override path
2. **Next to the executable** — for PyInstaller builds
3. **`Documents/CameraGrid/config.json`** — auto-created in DB mode on first layout save
4. **Project root** — for development (`python -m src.main`)

If no config file exists, the app uses defaults and will auto-create one on the first layout save.

### Full schema

```json
{
  "title": "My Camera Grid",
  "fullscreen": false,
  "fps": 30,
  "cameras": [
    {
      "name": "Front Door",
      "url": "rtsp://192.168.1.100:554/stream1",
      "protocol": "rtsp"
    },
    {
      "name": "Backyard",
      "url": "http://192.168.1.101/mjpg",
      "protocol": "http"
    }
  ]
}
```

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `title` | No | `"Camera Grid"` | Window title |
| `fullscreen` | No | `false` | Start in fullscreen |
| `fps` | No | `30` | Display frame rate (1–60). Higher = smoother, more CPU |
| `cameras` | Only in local mode | — | Array of camera objects. **Optional in DB mode** (cameras come from MySQL) |

### Camera object

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `name` | Yes | — | Display name on the title bar |
| `url` | Only in local mode | — | RTSP/HTTP/HTTPS URL or local file path. Not needed in DB mode (URLs stay in MySQL) |
| `protocol` | No | `"rtsp"` | `"rtsp"`, `"http"`, or `"https"` |

## MySQL database mode (recommended for production)

When `src/database.py` exists, the app loads cameras directly from MySQL. This is the recommended setup for company deployments:

### How it works

1. `src/database.py` contains hardcoded MySQL credentials and a SQL query
2. The query selects cameras assigned to the current machine (by hostname)
3. Camera URLs are fetched from MySQL at startup and **never written to disk**
4. Only camera **positions** are saved to `Documents/CameraGrid/config.json`
5. If the DB is unreachable, the app falls back to cameras listed in `config.json`

### Security model

- **Credentials compiled into the .exe** — no config file contains DB passwords
- **`src/database.py` is gitignored** — real credentials never end up in the repository
- **`src/database.example.py` is committed** — serves as a template for the real file
- **Prepared statements** (`%s` placeholder) — SQL injection safe

### `database.py` structure

```python
def _get_db_config() -> dict:
    return {
        "host": "192.168.1.50", "port": 3306,
        "user": "kamery_player", "password": "your_password",
        "database": "kamery",
    }

def _get_query() -> str:
    return """
        SELECT kamery.id, kamery.url, kamery.url2, kamery.url3,
               kamery.name, cam_players.stream_nr
        FROM cam_players
        LEFT JOIN kamery ON cam_players.camera_id = kamery.id
        WHERE cam_players.player_ip = %s
        ORDER BY cam_players.motion_detect_priority DESC
    """
```

The `%s` placeholder receives the machine's hostname (`socket.gethostname()`) via PyMySQL's parameterization.

## Layout

Unlike traditional grid viewers, Camera Grid uses a **free-form layout**. Each camera is an independent window that you can:

- **Drag** by the green title bar to reposition
- **Resize** from any edge or corner
- **Snap** face-to-face with other cameras when edges are close

The first time you run the app with new cameras (no saved positions), they auto-arrange in a grid. After that, every move is saved automatically.

If you delete the config file, the app will auto-arrange again on next launch.

## Saving layout

Camera positions save automatically **800ms after you stop dragging/resizing**. They're also saved when you close the app. No save button needed.

The config file stores positions as fractions (0.0–1.0), so the layout scales to any screen size.

## Adding/removing cameras

### In local config mode

Click the **"+ Add Camera"** button in the toolbar to add a camera at runtime. It'll appear at a free spot in the layout.

To remove a camera permanently, edit `config.json` directly:

```json
{
  "cameras": [
    { "name": "Warehouse A1", "url": "rtsp://10.0.0.50:554/ch1", "protocol": "rtsp" },
    { "name": "Parking Lot", "url": "http://10.0.0.60/mjpg", "protocol": "http" }
  ]
}
```

### In DB mode

Cameras are managed in MySQL. Add/remove entries from the `cam_players` table (or your equivalent) — the next app restart picks them up automatically. Positions persist across restarts as long as the camera names match.

## Hiding cameras (without removing them)

Each camera has a green **ON** button in its title bar. Click it to toggle the camera off — it disappears from the grid and VLC stops streaming (saves CPU/bandwidth). Click again to bring it back at its saved position.

The toolbar shows one toggle button per camera so you can see at a glance which cameras are on/off.

## RTSP tips

- Add `/h264` or `/ch1/main` suffixes depending on your camera brand
- For Hikvision: `rtsp://user:pass@192.168.1.100:554/Streaming/Channels/101`
- For Dahua: `rtsp://user:pass@192.168.1.100:554/cam/realmonitor?channel=1&subtype=0`
- VLC uses TCP transport for RTSP, which is more reliable than UDP
- Authentication goes in the URL: `rtsp://admin:password@192.168.1.100:554/stream`

## Troubleshooting

| Symptom | Likely fix |
|---------|-----------|
| VLC DLL not found | Install VLC from [videolan.org](https://www.videolan.org/vlc/) |
| Black screen/camera won't connect | Camera URL is wrong or unreachable — test the URL in VLC first |
| Video is laggy/stuttering | Lower the network distance or increase network bandwidth |
| One camera goes white for a sec | VLC reconnecting — normal for unstable connections |
| Close freezes for a few seconds | VLC is waiting for RTSP disconnect — it times out after 2 seconds |
| `.exe` exits silently immediately | Missing `src/database.py` in the build — make sure it exists before running PyInstaller |
| `.exe` shows "No cameras found" | Either the DB is unreachable or the config has no cameras list. Check MySQL connection |
| `d3d11va` / `dxva2` errors in console | Cosmetic — VLC tried hardware decode but the GPU doesn't support HEVC. Software fallback is active |