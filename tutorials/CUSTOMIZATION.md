# Customization Guide

## Config file format

The app reads `config.json` from the project root. You can also set the `CAMGRID_CONFIG` environment variable to point to a different path.

### Full schema

```json
{
  "title": "My Camera Grid",
  "layout": "3x3",
  "fullscreen": true,
  "fps": 20,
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
| `layout` | No | `"2x2"` | Grid format `"rows x cols"` |
| `fullscreen` | No | `false` | Start in fullscreen |
| `fps` | No | `15` | Target FPS per camera |
| `cameras` | Yes | — | Array of camera objects |

### Camera object

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `name` | Yes | — | Display name in the grid |
| `url` | Yes | — | RTSP/HTTP/HTTPS URL or local file path |
| `protocol` | No | `"rtsp"` | `"rtsp"`, `"http"`, or `"https"` |

## Changing the grid

### per-PC layouts

Copy `config.json` to each computer and edit the `layout` field. Examples:

- `"1x1"` — single camera, full screen
- `"2x2"` — 4 cameras in a 2x2 grid
- `"3x3"` — 9 cameras
- `"2x3"` — 2 rows, 3 columns (6 cameras)
- `"3x2"` — 3 rows, 2 columns (6 cameras)
- `"4x4"` — 16 cameras

### At runtime

Press **1**, **2**, **3**, or **4** to instantly switch between 1x1, 2x2, 3x3, 4x4 layouts. You can also click the layout buttons at the bottom of the window.

## Adding/removing cameras

Edit the `cameras` array in `config.json`, then restart the app.

```json
{
  "cameras": [
    { "name": "Warehouse A1", "url": "rtsp://10.0.0.50:554/ch1", "protocol": "rtsp" },
    { "name": "Warehouse A2", "url": "rtsp://10.0.0.50:554/ch2", "protocol": "rtsp" },
    { "name": "Parking Lot", "url": "http://10.0.0.60/mjpg", "protocol": "http" }
  ]
}
```

> **Grid limit:** If you add 6 cameras but your layout is "2x2", only the first 4 will show. Increase the layout size to see all cameras.

## RTSP tips

- Add `/h264` or `/ch1/main` suffixes depending on your camera brand
- For Hikvision: `rtsp://user:pass@192.168.1.100:554/Streaming/Channels/101`
- For Dahua: `rtsp://user:pass@192.168.1.100:554/cam/realmonitor?channel=1&subtype=0`
- For RTSP over TCP (more reliable): try adding `?tcp` to the URL or set OpenCV backend

## Troubleshooting

| Symptom | Likely fix |
|---------|-----------|
| "No Signal" shown | Camera URL is wrong or unreachable — ping it from that PC |
| "Reconnecting..." flashing | Weak network — try reducing FPS to 5-10 |
| High CPU usage | Lower FPS in config (try 10 instead of 15) |
| Stream lags behind real-time | Your network can't handle all streams at once — reduce cameras per grid or lower FPS |
| Black screen on Windows | Install Visual C++ Redistributable (OpenCV needs it) |
| RTSP doesn't connect | Some cameras require authentication in the URL: `rtsp://admin:password@192.168.1.100:554/stream` |
