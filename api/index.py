# -*- coding: utf-8 -*-
"""Vercel entry point: every path is rewritten here (vercel.json) and served by the WSGI app."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from stremio.addon import app  # noqa: E402,F401
