# -*- coding: utf-8 -*-
"""Package Kodi add-ons from this repo into installable zips.

    python tools/build.py            -> dist/<addon-id>-<version>.zip for every add-on folder

Every folder in the repo root that contains an addon.xml is treated as an add-on.
"""
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}
SKIP_EXT = (".pyc", ".pyo")


def addon_dirs():
    for name in sorted(os.listdir(ROOT)):
        path = os.path.join(ROOT, name)
        if os.path.isfile(os.path.join(path, "addon.xml")):
            yield path


def build(addon_dir):
    root = ET.parse(os.path.join(addon_dir, "addon.xml")).getroot()
    addon_id, version = root.get("id"), root.get("version")
    if os.path.basename(addon_dir) != addon_id:
        sys.exit("folder %s must be named like the add-on id %s" % (addon_dir, addon_id))
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, "%s-%s.zip" % (addon_id, version))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirnames, filenames in os.walk(addon_dir):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for f in filenames:
                if f.endswith(SKIP_EXT):
                    continue
                full = os.path.join(dirpath, f)
                # zip entries must start with the add-on id folder and use '/'
                arc = os.path.relpath(full, ROOT).replace(os.sep, "/")
                z.write(full, arc)
    print("built", os.path.relpath(out, ROOT))
    return out


if __name__ == "__main__":
    for d in addon_dirs():
        build(d)
