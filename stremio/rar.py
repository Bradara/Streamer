# -*- coding: utf-8 -*-
"""RAR archives of subtitles (most of subs.sab.bz and subsunacs.net) through an external program.

Python cannot unpack RAR. Inside Kodi vfs.libarchive does it; here it is 7-Zip:
    bin/7zzs                         official static Linux build of 7-Zip (7-zip.org), used on Vercel;
                                     see bin/7zzs-License.txt
    C:\\Program Files\\7-Zip\\7z.exe  on Windows, for local testing
    7zz / 7z / unrar / bsdtar        whichever is on PATH otherwise
STREAMER_UNRAR may name the program explicitly.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile

from .common import CACHE_DIR, HERE, log

BUNDLED = os.path.join(HERE, "bin", "7zzs")
_TOOL = []


def _find_tool():
    if _TOOL:
        return _TOOL[0]
    tool = os.environ.get("STREAMER_UNRAR")
    if not tool and sys.platform.startswith("linux") and os.path.exists(BUNDLED):
        tool = BUNDLED
        if not os.access(tool, os.X_OK):
            # the deployed file may have lost its executable bit: run a copy from /tmp
            os.makedirs(CACHE_DIR, exist_ok=True)
            tool = os.path.join(CACHE_DIR, "7zzs")
            if not os.path.exists(tool):
                shutil.copyfile(BUNDLED, tool)
            os.chmod(tool, os.stat(tool).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if not tool and os.name == "nt":
        for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            candidate = os.path.join(base, "7-Zip", "7z.exe")
            if base and os.path.exists(candidate):
                tool = candidate
                break
    if not tool:
        for name in ("7zz", "7z", "unrar", "bsdtar"):
            tool = shutil.which(name)
            if tool:
                break
    _TOOL.append(tool)
    log("RAR tool: %s" % (tool or "none"))
    return tool


def _command(tool, archive, out):
    name = os.path.basename(tool).lower()
    if name.startswith("unrar"):
        return [tool, "x", "-y", "-idq", archive, out + os.sep]
    if name.startswith("bsdtar"):
        return [tool, "-xf", archive, "-C", out]
    return [tool, "x", "-y", "-bd", "-bso0", "-bsp0", "-o" + out, archive]


def opener(data):
    """[(file name, fetch)] of the subtitle files in a RAR archive (nested archives included)."""
    from resources.lib.subtitles import sources
    tool = _find_tool()
    if not tool:
        return []
    os.makedirs(CACHE_DIR, exist_ok=True)
    work = tempfile.mkdtemp(prefix="rar", dir=CACHE_DIR)
    try:
        archive = os.path.join(work, "a.rar")
        out = os.path.join(work, "out")
        os.makedirs(out)
        with open(archive, "wb") as fh:
            fh.write(data)
        result = subprocess.run(_command(tool, archive, out), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=20)
        if result.returncode not in (0, 1):  # 1: warnings (7-Zip)
            log("RAR: %s exited with %d: %s" % (tool, result.returncode, result.stderr[:200]))
        found = []
        for root, _, names in os.walk(out):
            for name in names:
                with open(os.path.join(root, name), "rb") as fh:
                    content = fh.read()
                low = name.lower()
                if low.endswith(sources.SUB_EXT):
                    found.append((name, (lambda c=content: c)))
                elif low.endswith((".zip", ".rar")):
                    found.extend(sources._unpack(content))
        return found
    except Exception as e:
        log("RAR failed: %r" % e)
        return []
    finally:
        shutil.rmtree(work, ignore_errors=True)
