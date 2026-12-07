# A plain TCP listener that does NOT look like OpenCode (name and command line
# contain no "opencode"), used to test that the start/stop scripts leave a
# foreign program on the port alone. It answers HTTP requests with a minimal
# "200 OK {}" reply so harness probes never hang; request content is never
# logged or printed.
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
    print("neutral listener: missing --hostname/--port", file=sys.stderr)
    sys.exit(2)

BODY = b"{}"
RESP = (
    b"HTTP/1.1 200 OK\r\n"
    b"Content-Type: application/json\r\n"
    b"Content-Length: " + str(len(BODY)).encode() + b"\r\n"
    b"Connection: close\r\n"
    b"\r\n" + BODY
)


def serve_conn(conn):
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
print("neutral listener on %s:%s" % (host, port), flush=True)
while True:
    try:
        conn, _ = s.accept()
    except Exception:
        time.sleep(0.2)
        continue
    t = threading.Thread(target=serve_conn, args=(conn,), daemon=True)
    t.start()
