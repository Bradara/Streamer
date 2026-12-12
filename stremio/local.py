# -*- coding: utf-8 -*-
"""Run the add-on on this computer, for testing:

    python -m stremio.local [port]

Then in Stremio on the same computer: Add-ons -> paste http://127.0.0.1:7000/manifest.json
(Stremio accepts plain http only for 127.0.0.1; everything else needs https).
"""
import os
import sys
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from stremio.addon import app
else:
    from .addon import app


class ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Handler(WSGIRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 7000
    httpd = make_server("127.0.0.1", port, app, server_class=ThreadingServer, handler_class=Handler)
    print("Streamer: http://127.0.0.1:%d/configure" % port)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
