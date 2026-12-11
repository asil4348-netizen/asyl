"""Start an isolated Render demo with fictional data and an ephemeral database."""

import argparse
import os
import secrets
import sys
from pathlib import Path
from tempfile import gettempdir

from access_control import store_credentials
from server import https_origin


def main():
    try:
        origin = https_origin(os.environ.get("RENDER_EXTERNAL_URL", ""))
    except argparse.ArgumentTypeError:
        raise SystemExit("RENDER_EXTERNAL_URL must contain the Render HTTPS service URL.") from None

    os.umask(0o077)
    data_dir = os.environ.get("SCHOOL_DATA_DIR")
    if data_dir:
        directory = Path(data_dir)
        if not directory.is_absolute() or not directory.is_dir():
            raise SystemExit("SCHOOL_DATA_DIR must point to an existing absolute directory.")
    else:
        directory = Path(gettempdir()) / "mektep-render-demo"
        directory.mkdir(mode=0o700, exist_ok=True)
    database = directory / "school.sqlite3"
    os.environ.pop("SCHOOL_DEMO_VIEWER_PASSWORD", None)
    passwords = {
        "admin": os.environ.pop("SCHOOL_DEMO_ADMIN_PASSWORD", ""),
        "viewer": secrets.token_urlsafe(32),
    }
    try:
        store_credentials(database, passwords)
    except ValueError:
        raise SystemExit("Set SCHOOL_DEMO_ADMIN_PASSWORD to a password of 12–256 characters in Render.") from None

    server = Path(__file__).with_name("server.py")
    os.execv(sys.executable, [
        sys.executable, str(server), "--host", "0.0.0.0", "--port", os.environ.get("PORT", "10000"),
        "--database", str(database), "--https-origin", origin, "--public-demo",
    ])


if __name__ == "__main__":
    main()
