#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Integration test for the Maimuna provider class using Playwright."""
import importlib
import importlib.util
import sys
import os
import types

# Load maimuna.py directly (skipping __init__.py which imports all providers)
_base_path = os.path.join(os.path.dirname(__file__),
                          "..", "plugin.video.streamer", "resources", "lib",
                          "providers")
# Create a stub providers.base module
_base_spec = importlib.util.spec_from_file_location(
    "providers.base", os.path.join(_base_path, "base.py"))
_base_mod = importlib.util.module_from_spec(_base_spec)
# providers package stub
sys.modules["providers"] = types.ModuleType("providers")
sys.modules["providers.base"] = _base_mod
_base_spec.loader.exec_module(_base_mod)

_mai_spec = importlib.util.spec_from_file_location(
    "providers.maimuna", os.path.join(_base_path, "maimuna.py"))
_mai_mod = importlib.util.module_from_spec(_mai_spec)
sys.modules["providers.maimuna"] = _mai_mod
_mai_spec.loader.exec_module(_mai_mod)

Maimuna = _mai_mod.Maimuna


def main():
    username = sys.argv[1] if len(sys.argv) > 1 else ""
    password = sys.argv[2] if len(sys.argv) > 2 else ""

    print("Creating Maimuna provider (username=%s)" % (username or "anonymous"))
    prov = Maimuna(username=username, password=password)

    print("\n--- categories() ---")
    for c in prov.categories():
        print("  %s: %s (%s)" % (c["id"], c["title"], c["kind"]))

    print("\n--- browse('movies_new') ---")
    items, has_more = prov.browse("movies_new")
    print("  Items: %d, has_more: %s" % (len(items), has_more))
    for it in items[:5]:
        print("  %s: %s  [%s]" % (it["id"], it["title"][:60], it.get("info", "")))

    print("\n--- search('matrix', 'video') ---")
    items, has_more = prov.search("matrix", "video")
    print("  Items: %d, has_more: %s" % (len(items), has_more))
    for it in items[:5]:
        print("  %s: %s  [%s]" % (it["id"], it["title"][:60], it.get("info", "")))

    if items:
        item_id = items[0]["id"]
        print("\n--- files('%s') ---" % item_id)
        result = prov.files(item_id)
        print("  Name:", result.get("name", "")[:60])
        print("  Torrent (magnet):", (result.get("torrent") or "None")[:80])
        print("  Plot:", (result.get("plot") or "")[:100])
        print("  Thumb:", result.get("thumb", "")[:60])
        print("  Files:", len(result.get("files", [])))

    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
