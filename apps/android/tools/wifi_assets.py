"""Prepare and serve only CopyCut's local test media and models over HTTPS."""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "build" / "wifi"
APP = BASE / "catalog"
KEY = BASE / "private.key"
CERT = APP / "local.crt"
CATALOG = APP / "downloads.json"
PREVIEWS = ROOT / "build" / "template-previews"
MODELS = ROOT / "build" / "phone-models"
PORT = 18746


def host():
    value = subprocess.check_output(["ipconfig", "getifaddr", "en0"], text=True).strip()
    address = ipaddress.IPv4Address(value)
    if not address.is_private or address.is_loopback:
        raise ValueError("Connect the Mac to a private Wi-Fi network")
    return str(address)


def source(name):
    if name.startswith("models/"):
        return MODELS / name.removeprefix("models/")
    return PREVIEWS / Path(name).name


def prepare():
    APP.mkdir(parents=True, exist_ok=True)
    address = host()
    dns = subprocess.check_output(["scutil", "--get", "LocalHostName"], text=True).strip()
    if not re.fullmatch(r"[A-Za-z0-9-]+", dns):
        raise ValueError("Invalid local hostname")
    dns += ".local"
    if not KEY.exists() or not CERT.exists():
        config = BASE / "openssl.cnf"
        config.write_text(
            "[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=server\n"
            f"[dn]\nCN={dns}\n[server]\nsubjectAltName=DNS:{dns},IP:{address},IP:10.0.2.2\n"
            "extendedKeyUsage=serverAuth\nbasicConstraints=critical,CA:FALSE\n"
        )
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-sha256",
                "-days",
                "365",
                "-keyout",
                KEY,
                "-out",
                CERT,
                "-config",
                config,
            ],
            check=True,
        )
        KEY.chmod(0o600)
    names = [f"previews/{p.stem}.mp4" for p in sorted((ROOT / "templates").glob("*.json"))]
    names.extend(
        f"models/{part}.onnx" for part in ["looks", "cutouts/enc", "cutouts/first", "cutouts/track"]
    )
    files = []
    for name in names:
        path = source(name)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append({"name": name, "size": path.stat().st_size, "hash": digest})
    CATALOG.write_text(json.dumps({"hosts": [address, dns], "port": PORT, "files": files}))
    print(f"Prepared {len(files)} files for {address}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        path = self.server.allowed.get(self.path)
        if not path or not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        header = self.headers.get("Range")
        offset = 0
        if header:
            match = re.fullmatch(r"bytes=(\d{1,15})-", header)
            if not match or (offset := int(match[1])) >= size:
                return self.send_error(416)
        with path.open("rb") as stream:
            stream.seek(offset)
            self.send_response(206 if header else 200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size - offset))
            self.send_header("Accept-Ranges", "bytes")
            if header:
                self.send_header("Content-Range", f"bytes {offset}-{size - 1}/{size}")
            self.end_headers()
            try:
                while block := stream.read(256 * 1024):
                    self.wfile.write(block)
            except (ConnectionError, ssl.SSLError, TimeoutError):
                return


def serve():
    catalog = json.loads(CATALOG.read_text())
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(CERT, KEY)
    allowed = {"/" + f["hash"]: source(f["name"]) for f in catalog["files"]}
    servers = []
    for ip in [host(), "127.0.0.1"]:
        server = ThreadingHTTPServer((ip, PORT), Handler)
        server.allowed = allowed
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"CopyCut ready on {host()}:{PORT} for 4 hours. Press Ctrl-C to stop.", flush=True)
    try:
        time.sleep(4 * 3600)
    except KeyboardInterrupt:
        pass
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "serve"])
    os.umask(0o077)
    if parser.parse_args().action == "prepare":
        prepare()
    else:
        serve()
