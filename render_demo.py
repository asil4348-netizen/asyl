"""Start an isolated Render demo with fictional data and an ephemeral database."""

import argparse
import os
import sys
from pathlib import Path
from tempfile import gettempdir

from access_control import read_credentials, store_credentials
from demo_data import DEMO_DATA
from server import https_origin, initialize_records, valid_state


def main():
    try:
        origin = https_origin(os.environ.get("RENDER_EXTERNAL_URL", ""))
    except argparse.ArgumentTypeError:
        raise SystemExit("RENDER_EXTERNAL_URL must contain the Render HTTPS service URL.") from None

    os.umask(0o077)
    directory = Path(gettempdir()) / "mektep-render-demo"
    directory.mkdir(mode=0o700, exist_ok=True)
    database = directory / "school.sqlite3"
    passwords = {
        "admin": os.environ.pop("SCHOOL_DEMO_ADMIN_PASSWORD", ""),
        "viewer": os.environ.pop("SCHOOL_DEMO_VIEWER_PASSWORD", ""),
    }
    if read_credentials(database) is None:
        try:
            store_credentials(database, passwords)
        except ValueError:
            raise SystemExit("Set distinct demo passwords of 12–256 characters in the Render environment.") from None
    if not valid_state(DEMO_DATA):
        raise SystemExit("The demo data does not match the application schema.")
    initialize_records(database, DEMO_DATA)

    server = Path(__file__).with_name("server.py")
    os.execv(sys.executable, [
        sys.executable, str(server), "--host", "0.0.0.0", "--port", os.environ.get("PORT", "10000"),
        "--database", str(database), "--https-origin", origin,
    ])


if __name__ == "__main__":
    main()
