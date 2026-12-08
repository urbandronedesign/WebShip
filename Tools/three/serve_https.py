"""Serve the WebShip three.js viewer over HTTPS on the local network, for the Quest Browser without adb.

  python Tools/three/serve_https.py --project E:/UE5Projects/ArchvizInteriorvol3 [--port 8960] [--cert c.pem --key k.pem]

Why: WebXR (ENTER VR) needs a secure context. http://localhost is one, which is what the adb route gives
(`adb reverse`); http://<this PC's LAN address> is NOT, so the Quest Browser loads the page but offers no VR. HTTPS
on the LAN address is a secure context, even with a self-signed certificate the visitor clicked past.

Same files and same URLs as serve.py (it reuses serve.py's Handler unchanged: viewer at /, <Project>/WebShip/three at
/scene/), but bound to every interface (0.0.0.0), so anyone on the network can load the scene while it runs.

Certificate: --cert/--key if given; else a self-signed one kept per PC in %LOCALAPPDATA%\\WebShip\\cert, made with
openssl (Git for Windows ships it) and remade when this PC's addresses change (it names each address, and the Quest
Browser checks the name against the URL before offering "Proceed"). The headset shows a warning once per browser
session: Advanced > Proceed.
"""
import argparse
import functools
import http.server
import os
import shutil
import socket
import ssl
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from serve import Handler, VIEWER  # noqa: E402  (the same handler: one place decides what is served)

CERT_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "WebShip", "cert")


def lan_addresses():
    """This PC's IPv4 addresses other than loopback / link-local, the route to the internet first (the likely Wi-Fi
    or Ethernet the headset shares); Hyper-V / WSL switches come after it."""
    found = []
    try:  # the interface the default route uses: no packet is sent by a UDP connect
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    out = []
    for ip in found:
        if ip not in out and not ip.startswith(("127.", "169.254.")):
            out.append(ip)
    return out


def find_openssl():
    exe = shutil.which("openssl")
    if exe:
        return exe
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
        for rel in (r"Git\usr\bin\openssl.exe", r"Git\mingw64\bin\openssl.exe", r"Programs\Git\usr\bin\openssl.exe"):
            p = os.path.join(base, rel)
            if base and os.path.isfile(p):
                return p
    return None


def ensure_certificate(ips):
    """Self-signed certificate for these addresses + localhost; reused while the addresses stay the same."""
    cert, key, names = (os.path.join(CERT_DIR, n) for n in ("cert.pem", "key.pem", "addresses.txt"))
    wanted = "\n".join(sorted(ips))
    if os.path.isfile(cert) and os.path.isfile(key) and os.path.isfile(names):
        with open(names, encoding="utf-8") as f:
            if f.read() == wanted:
                return cert, key
    openssl = find_openssl()
    if not openssl:
        sys.exit("WebShip: no openssl to make a certificate (install Git for Windows, or pass --cert and --key).")
    os.makedirs(CERT_DIR, exist_ok=True)
    san = ",".join([f"IP:{ip}" for ip in ips] + ["IP:127.0.0.1", "DNS:localhost"])
    cmd = [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "825", "-keyout", key, "-out", cert,
           "-subj", "/CN=WebShip viewer", "-addext", f"subjectAltName={san}"]
    env = dict(os.environ, MSYS_NO_PATHCONV="1")  # Git's openssl would rewrite "/CN=..." as a path
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode != 0 or not os.path.isfile(cert):
        sys.exit(f"WebShip: openssl could not make the certificate:\n{r.stderr.strip()}")
    with open(names, "w", encoding="utf-8") as f:
        f.write(wanted)
    print(f"  new certificate for {', '.join(ips)} in {CERT_DIR}", flush=True)
    return cert, key


class TlsServer(http.server.ThreadingHTTPServer):
    """The TLS handshake runs in each connection's own thread (do_handshake_on_connect=False on the listening socket,
    so accept() never waits on a client), and a visitor still on the certificate warning page is not an error."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ssl.SSLError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError,
                                          TimeoutError)):
            return
        super().handle_error(request, client_address)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, help="Unreal project folder (with WebShip/three/collision.glb)")
    ap.add_argument("--port", type=int, default=8960)
    ap.add_argument("--cert", help="PEM certificate (default: a self-signed one made for this PC)")
    ap.add_argument("--key", help="PEM private key of --cert")
    ap.add_argument("--verbose", action="store_true", help="print every request (access log)")
    a = ap.parse_args()
    if bool(a.cert) != bool(a.key):
        sys.exit("WebShip: --cert and --key go together.")
    scene = os.path.join(os.path.abspath(a.project), "WebShip", "three")
    if not os.path.isfile(os.path.join(scene, "collision.glb")):
        sys.exit(f"WebShip: nothing exported yet for this project ({scene}). "
                 "In the editor: WebShip > Export for three.js / WebXR.")
    ips = lan_addresses()
    if not ips:
        sys.exit("WebShip: this PC has no network address (not connected?). The headset must be on the same network.")
    cert, key = (a.cert, a.key) if a.cert else ensure_certificate(ips)

    Handler.scene_dir = scene
    Handler.verbose = a.verbose
    Handler.timeout = 30  # a connection that stalls (half a handshake) is closed instead of holding a thread
    try:
        httpd = TlsServer(("0.0.0.0", a.port), functools.partial(Handler, directory=VIEWER))
    except OSError:
        sys.exit(f"WebShip: port {a.port} is already in use (another preview window still open?). Close it and retry.")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True, do_handshake_on_connect=False)

    print(f"WebShip viewer running over HTTPS on the network (port {a.port}).\n"
          f"  In the Quest Browser open:  https://{ips[0]}:{a.port}/"
          + "".join(f"\n                          or:  https://{ip}:{a.port}/" for ip in ips[1:]) + "\n"
          f"  Warning page: Advanced > Proceed (self-signed certificate). Then ENTER VR.\n"
          f"  The headset needs the same network as this PC, and internet (three.js loads from cdn.jsdelivr.net).\n"
          f"  scene: {scene}\n"
          f"  Close this window to stop it. Problems (missing files) are listed below; nothing below = all good.\n",
          flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
