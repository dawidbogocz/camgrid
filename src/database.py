"""
Database camera source — credentials are hardcoded for security.

Camera URLs, connection details, and the SQL query live in this
source file so they are compiled into the .exe and not visible
in config files. Edit this file before building the .exe for
your deployment.

To use config.json cameras instead (for development/testing),
delete or rename this file — the app falls back gracefully.
"""

import logging
import socket
from typing import Any

logger = logging.getLogger("camgrid.db")


def _get_db_config() -> dict[str, Any]:
    """Return MySQL connection parameters.

    ============================================================
    EDIT THESE VALUES before building the .exe for your network.
    ============================================================
    """
    return {
        "host": "192.168.1.50",
        "port": 3306,
        "user": "kamery_player",
        "password": "your_password_here",
        "database": "kamery",
    }


def _get_query() -> str:
    """Return the SQL query to fetch cameras for this machine.

    The ``{hostname}`` placeholder is replaced with the machine's
    hostname at runtime (``socket.gethostname()``).

    ============================================================
    EDIT THIS QUERY to match your database schema.
    ============================================================
    """
    return """
        SELECT
            kamery.id,
            kamery.url,
            kamery.url2,
            kamery.url3,
            kamery.name,
            cam_players.motion_detect_priority,
            cam_players.motion_detect_obj_size,
            cam_players.stream_nr,
            cam_players.display_duaration
        FROM cam_players
        LEFT JOIN kamery ON cam_players.camera_id = kamery.id
        WHERE cam_players.player_ip = %s
        ORDER BY cam_players.motion_detect_priority DESC
    """


def fetch_cameras() -> list[dict[str, str]]:
    """Connect to MySQL and fetch cameras assigned to this machine.

    Returns:
        List of camera dicts ``{"name", "url", "protocol"}``.

    Raises:
        ConnectionError if the DB is unreachable or auth fails.
        RuntimeError if the query returns unexpected data.
    """
    hostname = socket.gethostname()
    db_config = _get_db_config()
    query = _get_query()

    logger.info("Fetching cameras from DB for hostname=%s", hostname)
    logger.debug("Connecting to %s:%s/%s",
                 db_config["host"], db_config["port"], db_config["database"])

    try:
        import mysql.connector
    except ImportError:
        raise RuntimeError(
            "mysql-connector-python is not installed. "
            "Run: pip install mysql-connector-python"
        )

    try:
        conn = mysql.connector.connect(
            host=db_config["host"],
            port=db_config["port"],
            user=db_config["user"],
            password=db_config["password"],
            database=db_config["database"],
            connect_timeout=5,
        )
    except mysql.connector.Error as e:
        raise ConnectionError(f"MySQL connection failed: {e}")

    try:
        cursor = conn.cursor(prepared=True)
        cursor.execute(query, (hostname,))
        rows = cursor.fetchall()
        cursor.close()
    except mysql.connector.Error as e:
        conn.close()
        raise RuntimeError(f"MySQL query failed: {e}")

    conn.close()

    # Column index mapping (from the SELECT above)
    # 0: kamery.id, 1: url, 2: url2, 3: url3, 4: name,
    # 5: motion_detect_priority, 6: motion_detect_obj_size,
    # 7: stream_nr, 8: display_duaration
    cameras: list[dict[str, str]] = []
    for row in rows:
        if len(row) < 9:
            logger.warning("Skipping row with unexpected columns: %s", row)
            continue

        cam_id = row[0]
        url = row[1] or ""
        url2 = row[2] or ""
        url3 = row[3] or ""
        name = str(row[4] or f"Camera {cam_id}")
        stream_nr = row[7]

        # Pick the correct URL based on stream_nr
        if stream_nr == 2 and url2:
            url = url2
        elif stream_nr == 3 and url3:
            url = url3

        if not url:
            logger.warning("Camera %s has no URL for stream_nr=%s, skipping", name, stream_nr)
            continue

        # Determine protocol from URL
        if url.startswith("https://") or url.startswith("https:"):
            protocol = "https"
        elif url.startswith("http://") or url.startswith("http:"):
            protocol = "http"
        else:
            protocol = "rtsp"

        cameras.append({"name": name, "url": url, "protocol": protocol})

    logger.info("Loaded %d cameras from DB", len(cameras))
    return cameras