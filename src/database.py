"""
Database camera source — fetch cameras assigned to this machine from MySQL.

The config.json can have a ``database`` section instead of a hardcoded
``cameras`` list. On startup, the app queries MySQL for cameras assigned
to the current hostname or IP address. Camera URLs stay in the DB —
users who open config.json won't see them.

Config format::

    {
      "database": {
        "host": "192.168.1.50",
        "port": 3306,
        "user": "camgrid",
        "password": "secret",
        "database": "camera_system",
        "query": "SELECT name, url, protocol FROM cameras WHERE hostname = '{hostname}' OR ip_address = '{ip}'"
      }
    }

The ``query`` field is optional. If omitted, a sensible default is used:
``SELECT name, url, protocol FROM cameras WHERE hostname = '{hostname}' OR ip_address = '{ip}'``.

Placeholders:
    ``{hostname}`` — replaced with ``socket.gethostname()``
    ``{ip}``       — replaced with the local machine's primary IP

Column order in the query must be: name, url, protocol.
"""

import logging
import socket
from typing import Any

logger = logging.getLogger("camgrid.db")

DEFAULT_QUERY = (
    "SELECT name, url, protocol FROM cameras "
    "WHERE hostname = '{hostname}' OR ip_address = '{ip}'"
)


def _get_local_ip() -> str:
    """Get the primary local IP address by connecting to a dummy address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1)
        # Doesn't actually connect — just resolves the route
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def fetch_cameras(db_config: dict[str, Any]) -> list[dict[str, str]]:
    """Connect to MySQL and fetch cameras assigned to this machine.

    Args:
        db_config: Database connection parameters from config.json.
            Required keys: host, user, password, database.
            Optional keys: port (default 3306), query (default *DEFAULT_QUERY*).

    Returns:
        List of camera dicts ``{"name", "url", "protocol"}``.

    Raises:
        ConnectionError if the DB is unreachable or auth fails.
        RuntimeError if the query returns unexpected columns.
    """
    hostname = socket.gethostname()
    ip = _get_local_ip()

    query_template = db_config.get("query", DEFAULT_QUERY)
    query = query_template.format(hostname=hostname, ip=ip)

    logger.info(
        "Fetching cameras from DB for hostname=%s ip=%s", hostname, ip
    )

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
            port=db_config.get("port", 3306),
            user=db_config["user"],
            password=db_config["password"],
            database=db_config["database"],
            connect_timeout=5,
        )
    except mysql.connector.Error as e:
        raise ConnectionError(f"MySQL connection failed: {e}")

    try:
        cursor = conn.cursor()
        cursor.execute(query)
        rows = cursor.fetchall()
        cursor.close()
    except mysql.connector.Error as e:
        conn.close()
        raise RuntimeError(f"MySQL query failed: {e}")

    conn.close()

    cameras: list[dict[str, str]] = []
    for row in rows:
        if len(row) < 3:
            logger.warning("Skipping row with unexpected columns: %s", row)
            continue
        name, url, protocol = str(row[0]), str(row[1]), str(row[2])
        if protocol not in ("rtsp", "http", "https"):
            protocol = "rtsp"
        cameras.append({"name": name, "url": url, "protocol": protocol})

    logger.info("Loaded %d cameras from DB", len(cameras))
    return cameras