# Customization Guide

## Config file format

The app reads `config.json` from the same folder as the executable (or from the project root when running from source). You can also set the `CAMGRID_CONFIG` environment variable to point to a different path.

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
| `cameras` | Yes | — | Array of camera objects |

### Camera object

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `name` | Yes | — | Display name on the title bar |
| `url` | Yes | — | RTSP/HTTP/HTTPS URL or local file path |
| `protocol` | No | `"rtsp"` | `"rtsp"`, `"http"`, or `"https"` |

## Layout

Unlike traditional grid viewers, Camera Grid uses a **free-form layout**. Each camera is an independent window that you can:

- **Drag** by the green title bar to reposition
- **Resize** from any edge or corner
- **Snap** face-to-face with other cameras when edges are close

The first time you run the app with new cameras (no saved positions), they auto-arrange in a grid. After that, every move is saved automatically to `config.json`.

If you delete `config.json`, the app will auto-arrange again on next launch.

## Saving layout

Camera positions save automatically **800ms after you stop dragging/resizing**. They're also saved when you close the app. No save button needed.

The config file stores positions as fractions (0.0–1.0), so the layout scales to any screen size.

## Adding/removing cameras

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