# -*- coding: utf-8 -*-
"""Package the Kodi add-ons and generate the Kodi repository served by GitHub Pages.

    python tools/build.py

For every folder in the repo root that contains an addon.xml:
  dist/<id>-<version>.zip                  installable zip (for manual install / testing)
  docs/<id>/<id>-<version>.zip             what Kodi downloads from the repository
Plus:
  docs/addons.xml, docs/addons.xml.md5     repository index read by Kodi
  docs/<repository-id>-<version>.zip       the repository add-on itself, for first install
  docs/index.html (+ per-folder)           link listings so Kodi's "Add source" can browse it

GitHub Pages must publish the `docs` folder of the `main` branch.
Only the latest version of each add-on is kept in docs/.
"""
import hashlib
import html
import os
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
DOCS = os.path.join(ROOT, "docs")
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}
SKIP_EXT = (".pyc", ".pyo")


def addon_dirs():
    for name in sorted(os.listdir(ROOT)):
        path = os.path.join(ROOT, name)
        if os.path.isfile(os.path.join(path, "addon.xml")):
            yield path


def read_addon(addon_dir):
    with open(os.path.join(addon_dir, "addon.xml"), encoding="utf-8") as fh:
        text = fh.read()
    root = ET.fromstring(text.encode("utf-8"))
    return root.get("id"), root.get("version"), text


def make_zip(addon_dir, addon_id, out):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirnames, filenames in os.walk(addon_dir):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for f in sorted(filenames):
                if f.endswith(SKIP_EXT):
                    continue
                full = os.path.join(dirpath, f)
                # entries must start with the add-on id folder and use '/'
                z.write(full, os.path.relpath(full, ROOT).replace(os.sep, "/"))


def write_index(folder, title):
    entries = sorted(e for e in os.listdir(folder) if e != "index.html" and not e.startswith("."))
    links = "\n".join(
        '<li><a href="%s">%s</a></li>' % (
            html.escape(e + ("/" if os.path.isdir(os.path.join(folder, e)) else "")), html.escape(e))
        for e in entries)
    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as fh:
        fh.write('<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>%s</title></head>\n'
                 '<body><h1>%s</h1>\n<ul>\n%s\n</ul></body></html>\n' % (title, title, links))


def main():
    addons = []
    for d in addon_dirs():
        addon_id, version, xml_text = read_addon(d)
        if os.path.basename(d) != addon_id:
            sys.exit("folder %s must be named like the add-on id %s" % (d, addon_id))
        addons.append((d, addon_id, version, xml_text))

    os.makedirs(DIST, exist_ok=True)
    if os.path.isdir(DOCS):
        shutil.rmtree(DOCS)
    os.makedirs(DOCS)
    open(os.path.join(DOCS, ".nojekyll"), "w").close()  # serve files as-is

    index_parts = []
    for d, addon_id, version, xml_text in addons:
        name = "%s-%s.zip" % (addon_id, version)
        make_zip(d, addon_id, os.path.join(DIST, name))
        target = os.path.join(DOCS, addon_id)
        os.makedirs(target)
        shutil.copy(os.path.join(DIST, name), os.path.join(target, name))
        # Kodi shows these next to the add-on in the repository browser
        # (same relative path as in the <assets> of addon.xml)
        for asset in ("icon.png", "fanart.jpg", "resources/icon.png", "resources/fanart.jpg"):
            src = os.path.join(d, asset)
            if os.path.isfile(src):
                dst = os.path.join(target, asset)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy(src, dst)
        if addon_id.startswith("repository."):
            shutil.copy(os.path.join(DIST, name), os.path.join(DOCS, name))
        write_index(target, addon_id)
        body = xml_text.split("?>", 1)[1] if xml_text.lstrip().startswith("<?xml") else xml_text
        index_parts.append(body.strip())
        print("built", name)

    addons_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n'
                  + "\n\n".join(index_parts) + "\n</addons>\n")
    with open(os.path.join(DOCS, "addons.xml"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(addons_xml)
    with open(os.path.join(DOCS, "addons.xml.md5"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(hashlib.md5(addons_xml.encode("utf-8")).hexdigest())
    write_index(DOCS, "Bradara Kodi Repository")
    print("repository written to docs/")


if __name__ == "__main__":
    main()
