"""Explicit one-shot UART echo exchange. Never interpret payload bytes as records."""
from __future__ import annotations

import secrets
import time

from .. import monitoring, project_model
from .protocol import MAX_OUTPUT


def exchange(port, timeout, data):
    deadline = time.monotonic() + timeout
    session = secrets.token_hex(4).encode("ascii")
    report = data["echo"] = {"run_id": session.decode(), "bytes_sent": 0, "bytes_received": 0}
    raw = bytearray()
    payload = bytearray()

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError("UART echo deadline exceeded")
        return seconds

    def send(block):
        port.write_timeout = remaining()
        count = port.write(block)
        report["bytes_sent"] += count
        if count != len(block):
            raise OSError(f"short UART write: {count}/{len(block)}")

    def read(size):
        port.timeout = remaining()
        chunk = port.read(size)
        raw.extend(chunk)
        if len(raw) > MAX_OUTPUT:
            raise ValueError("UART capture exceeds 64 KiB")
        return chunk

    def line():
        start = len(raw)
        while True:
            byte = read(1)
            if not byte:
                raise TimeoutError("incomplete UART control line")
            if byte == b"\n":
                return bytes(raw[start:-1]).rstrip(b"\r")

    try:
        while True:
            record = line()
            if record == b"ECOS_ECHO READY 1 16 256":
                break
            if b"ECOS_ECHO" in record or b"ECOS_TEST" in record:
                raise ValueError("unexpected record before UART READY")
        send(b"START " + session)
        if line() != b"ECOS_ECHO ACK " + session:
            raise ValueError("UART session ACK mismatch")
        pattern = bytes(range(256))
        for _ in range(16):
            send(pattern)
            block = read(256)
            payload.extend(block)
            if len(block) != 256:
                raise TimeoutError(f"short UART echo: {len(payload)}/4096 bytes")
        if line() != b"ECOS_ECHO DONE 4096":
            raise ValueError("missing UART DONE after 4096 bytes")
        start = len(raw)
        # Keep the entire remaining window so a second session cannot pass.
        while time.monotonic() < deadline:
            if not read(min(4096, MAX_OUTPUT + 1 - len(raw))):
                break
        trailer = bytes(raw[start:])
        if b"ECOS_ECHO" in trailer:
            raise ValueError("extra UART control record")
        data["output"] = trailer.decode("utf-8")
    finally:
        report.update(bytes_received=len(payload), capture_hex=raw.hex())
        report["first_difference"] = next((i for i, b in enumerate(payload) if b != i % 256), None)
    if report["first_difference"] is not None:
        raise ValueError(f"UART echo differs at byte {report['first_difference']}")


def capture(context, root, args, data):
    board = project_model.resolve_project(context, project_root=root).get("board")
    if not board or not board.get("monitor"):
        raise monitoring.MonitorConfigurationError("UART echo requires Board monitor settings")
    baud = board["monitor"].get("baudrate", 115200)
    serial, _ = monitoring._serial_modules()
    data.update(port=args.port, baudrate=baud, device_identity_verified=False)
    with serial.Serial(port=args.port, baudrate=baud, timeout=args.timeout) as port:
        exchange(port, args.timeout, data)
