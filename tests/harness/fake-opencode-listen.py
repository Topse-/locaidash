# Fake "opencode" for testing templates/opencode/OpenCode-Server-start.ps1.
# Parses the serve arguments, records which environment variables the start
# script passed (presence only - secret VALUES are never written or printed),
# then listens on the given host:port. It answers every HTTP request with a
# minimal "200 OK {}" reply (Connection: close), so TCP and HTTP readiness
# checks both succeed. Request content is never logged or printed.
import os
import socket
import sys
import threading
import time

host = None
port = None
args = sys.argv[1:]
for i, a in enumerate(args):
    if a == "--hostname" and i + 1 < len(args):
        host = args[i + 1]
    elif a == "--port" and i + 1 < len(args):
        try:
            port = int(args[i + 1])
        except ValueError:
            port = None
if not host or not port:
    print("fake opencode: missing --hostname/--port", file=sys.stderr)
    sys.exit(2)

out = os.environ.get("FAKE_OUT")
if out:
    with open(out, "a", encoding="utf-8") as f:
        f.write("argv=%s\n" % " ".join(args))
        for name in ("OPENCODE_PASSWORD", "OPENCODE_SERVER_PASSWORD", "STRATA_API_KEY"):
            f.write("%s=%s\n" % (name, "present" if os.environ.get(name) else "absent"))
        f.write("STRATA_BASE_URL=%s\n" % (os.environ.get("STRATA_BASE_URL") or "absent"))
        f.write("OPENCODE_MODEL=%s\n" % (os.environ.get("OPENCODE_MODEL") or "absent"))

print("fake opencode serve listening on %s:%s" % (host, port))
sys.stdout.flush()

BODY = b"{}"
RESP = (
    b"HTTP/1.1 200 OK\r\n"
    b"Content-Type: application/json\r\n"
    b"Content-Length: " + str(len(BODY)).encode() + b"\r\n"
    b"Connection: close\r\n"
    b"\r\n" + BODY
)


def serve_conn(conn):
    # Read (and discard) whatever the client sends; never inspect or log it.
    try:
        conn.settimeout(5)
        try:
            conn.recv(65536)
        except Exception:
            pass
        conn.sendall(RESP)
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind((host, port))
s.listen(16)
print("listening", flush=True)
while True:
    try:
        conn, _ = s.accept()
    except Exception:
        time.sleep(0.2)
        continue
    t = threading.Thread(target=serve_conn, args=(conn,), daemon=True)
    t.start()
