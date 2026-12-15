"""Wake-on-LAN magic packets (UDP broadcast). Works from the same LAN as the PC."""
from __future__ import annotations

import re
import socket
import time


def magic_packet(mac: str) -> bytes:
    digits = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
    if len(digits) != 12:
        raise ValueError(f"invalid MAC address: {mac!r}")
    return b"\xff" * 6 + bytes.fromhex(digits) * 16


def send_magic(mac: str, broadcast: str = "255.255.255.255", port: int = 9, repeats: int = 3) -> None:
    packet = magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(repeats):
            sock.sendto(packet, (broadcast, port))
            time.sleep(0.1)
