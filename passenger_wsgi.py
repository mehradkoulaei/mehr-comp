"""WSGI entrypoint for LiteSpeed / Phusion Passenger / cPanel Python hosting."""

import os
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from app import application  # noqa: E402, F401
