"""Serve HELIX over HTTPS on the local network for the phone (camera + microphone need a secure context).

uv run python -m helix_ai.field.serve [--port 8443]

Creates a self-signed certificate for this Mac's LAN IP in data/field/tls (once), then runs the API + dashboard with
TLS on 0.0.0.0. On the phone open https://<LAN-IP>:8443/field.html and accept the certificate warning once.
Demo network: Mac and phone on the same hotspot. Nothing leaves the local network except the configured LLM / TTS calls.
"""
from __future__ import annotations

import argparse
import socket
import subprocess

from ..config import settings

TLS = settings.data_dir / "field" / "tls"


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def ensure_cert(ip: str) -> tuple[str, str]:
    TLS.mkdir(parents=True, exist_ok=True)
    key, crt = TLS / "key.pem", TLS / "cert.pem"
    stamp = TLS / "ip.txt"
    if not (key.exists() and crt.exists() and stamp.exists() and stamp.read_text() == ip):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "7", "-keyout", str(key),
                        "-out", str(crt), "-subj", "/CN=helix-field-demo",
                        "-addext", f"subjectAltName=IP:{ip},IP:127.0.0.1,DNS:localhost"], check=True, capture_output=True)
        stamp.write_text(ip)
    return str(key), str(crt)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8443)
    a = ap.parse_args()
    ip = lan_ip()
    key, crt = ensure_cert(ip)
    print(f"\n  Phone:     https://{ip}:{a.port}/field.html\n  Dashboard: https://{ip}:{a.port}/  (Field Copilot tab)\n")
    import uvicorn
    uvicorn.run("helix_ai.api.main:app", host="0.0.0.0", port=a.port, ssl_keyfile=key, ssl_certfile=crt)


if __name__ == "__main__":
    main()
