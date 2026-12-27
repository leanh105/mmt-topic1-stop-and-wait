"""
protocol.py - Dinh nghia khung goi tin 8 byte va cac tien ich dung chung
cho giao thuc Stop-and-Wait ARQ tren nen UDP socket.

Cau truc header co dinh 8 byte (thu tu byte mang - Big Endian, "!BBIH"):
    - seq         (1 byte, uint8)  : So thu tu luan phien 0 hoac 1
    - pkt_type    (1 byte, uint8)  : 0 = DATA, 1 = ACK, 2 = FIN
    - crc32       (4 byte, uint32) : Ma kiem tra CRC-32 tren header + payload
    - payload_len (2 byte, uint16) : Do dai thuc cua du lieu tai (0 - 1000 byte)
"""

from __future__ import annotations

import ctypes
import heapq
import os
import socket
import struct
import threading
import time
import zlib
from contextlib import contextmanager
from typing import Iterator

# Dinh dang header co dinh 8 byte theo thu tu byte mang
HEADER_FORMAT = "!BBIH"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 8 bytes

# Hang so loai goi tin
TYPE_DATA = 0
TYPE_ACK = 1
TYPE_FIN = 2

TYPE_NAMES = {
    TYPE_DATA: "DATA",
    TYPE_ACK: "ACK",
    TYPE_FIN: "FIN",
}

# Tham so mac dinh theo kich ban & bao cao Topic 1
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9000
DEFAULT_PAYLOAD_SIZE = 1000       # L = 1000 byte = 8000 bit
DEFAULT_LINK_CAPACITY_BPS = 1_000_000  # C = 1 Mbps
DEFAULT_TS = 0.008                # t_s = L / C = 8 ms
DEFAULT_TP = 0.010                # t_p = 10 ms moi chieu (RTT = 20 ms)
DEFAULT_RTO = 0.050               # RTO = 50 ms
MAX_UDP_BUFFER = 4096


def pkt_type_name(pkt_type: int) -> str:
    """Tra ve ten doc duoc cua loai goi tin."""
    return TYPE_NAMES.get(pkt_type, f"UNKNOWN({pkt_type})")


def compute_crc32(seq: int, pkt_type: int, payload: bytes) -> int:
    """Tinh ma kiem tra CRC-32 bao phu ca truong header (tru crc32) va payload."""
    header_without_crc = struct.pack(HEADER_FORMAT, seq, pkt_type, 0, len(payload))
    return zlib.crc32(header_without_crc + payload) & 0xFFFFFFFF


def pack_pkt(seq: int, pkt_type: int, payload: bytes = b"") -> bytes:
    """Dong goi header 8 byte kem du lieu tai thanh chuoi byte truyen qua UDP.

    Args:
        seq: So thu tu 1 bit (0 hoac 1).
        pkt_type: Loai goi tin (TYPE_DATA, TYPE_ACK, TYPE_FIN).
        payload: Du lieu tai dang bytes (mac dinh rong cho ACK/FIN).

    Returns:
        Chuoi bytes hoan chinh gom 8 byte header + payload.
    """
    if seq not in (0, 1):
        raise ValueError(f"seq phai la 0 hoac 1, nhan duoc: {seq}")
    if pkt_type not in TYPE_NAMES:
        raise ValueError(f"pkt_type khong hop le: {pkt_type}")
    if len(payload) > 0xFFFF:
        raise ValueError(f"payload qua lon: {len(payload)} bytes")

    crc = compute_crc32(seq, pkt_type, payload)
    header = struct.pack(HEADER_FORMAT, seq, pkt_type, crc, len(payload))
    return header + payload


def unpack_pkt(raw: bytes) -> tuple[int, int, bytes, bool]:
    """Giai goi du lieu tho tu UDP socket va kiem tra tinh toan ven CRC-32.

    Args:
        raw: Chuoi bytes nhan tu recvfrom().

    Returns:
        Bo 4 gia tri (seq, pkt_type, payload, is_valid).
    """
    if len(raw) < HEADER_SIZE:
        return 0, 0, b"", False

    seq, pkt_type, recv_crc, payload_len = struct.unpack(
        HEADER_FORMAT, raw[:HEADER_SIZE]
    )
    payload = raw[HEADER_SIZE : HEADER_SIZE + payload_len]

    # Kiem tra do dai thuc, gia tri truong hop le va ma CRC-32
    length_ok = len(raw) == HEADER_SIZE + payload_len
    fields_ok = (seq in (0, 1)) and (pkt_type in TYPE_NAMES)
    if not (length_ok and fields_ok):
        return seq, pkt_type, payload, False

    expected_crc = compute_crc32(seq, pkt_type, payload)
    is_valid = recv_crc == expected_crc
    return seq, pkt_type, payload, is_valid


def corrupt_packet(raw: bytes, byte_index: int | None = None) -> bytes:
    """Dao 1 bit trong goi tin de mo phong loi bit tren duong truyen."""
    if not raw:
        return raw
    buf = bytearray(raw)
    if byte_index is None:
        # Uu tien dao bit trong payload neu co, giu nguyen truong seq de log ro rang
        idx = HEADER_SIZE if len(buf) > HEADER_SIZE else len(buf) - 1
    else:
        idx = max(0, min(byte_index, len(buf) - 1))
    buf[idx] ^= 0x01
    return bytes(buf)


def format_payload_preview(payload: bytes, max_len: int = 24) -> str:
    """Trich xuat chuoi mo ta ngan gon tu payload (ho tro payload dem padding)."""
    cleaned = payload.rstrip(b"\x00")
    try:
        text = cleaned.decode("utf-8")
    except UnicodeDecodeError:
        text = repr(cleaned[:max_len])
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def make_fixed_payload(label: str, size: int = DEFAULT_PAYLOAD_SIZE) -> bytes:
    """Tao payload kich thuoc co dinh L byte chua nhan de kiem chung thu tu."""
    encoded = label.encode("utf-8")
    if len(encoded) >= size:
        return encoded[:size]
    return encoded + b"\x00" * (size - len(encoded))


@contextmanager
def high_res_timer() -> Iterator[None]:
    """Kich hoat do phan giai bo dinh thoi 1 ms tren Windows de mo phong
    chinh xac cac moc thoi gian 8 ms, 10 ms, 15 ms, 30 ms.
    """
    if os.name == "nt":
        winmm = ctypes.windll.winmm
        winmm.timeBeginPeriod(1)
        try:
            yield
        finally:
            winmm.timeEndPeriod(1)
    else:
        yield


def precise_sleep(duration: float) -> None:
    """Ngu chinh xac toi muc mili-giay bang ket hop sleep va perf_counter."""
    if duration <= 0:
        return
    target = time.perf_counter() + duration
    while True:
        remaining = target - time.perf_counter()
        if remaining <= 0:
            break
        if remaining > 0.0025:
            time.sleep(remaining - 0.002)
        else:
            # Spin-wait ngan (< 2.5 ms) de tranh vuot nguong lap lich cua OS
            pass


class DelayedUDPSender:
    """Bo gia lap tre lan truyen (propagation delay t_p) bat dong bo tren kenh UDP.

    Cho phep goi tin di chuyen tren duong truyen trong thoi gian t_p trong khi
    Sender da bat dau dem bo dinh thoi RTO ngay sau khi phat xong goi tin (t_s).
    Dieu nay phan anh dung ban chat vat ly cua mang va tai hien chinh xac hien
    tuong truyen trung khi RTO < RTT.
    """

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._queue: list[tuple[float, int, bytes, tuple[str, int]]] = []
        self._counter = 0
        self._cond = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(
            target=self._worker, name="DelayedUDPSender", daemon=True
        )
        self._thread.start()

    def send_after(
        self, delay: float, data: bytes, addr: tuple[str, int]
    ) -> None:
        """Dat lich gui goi UDP toi addr sau khoang tre delay (giay)."""
        deliver_at = time.perf_counter() + max(0.0, delay)
        with self._cond:
            if self._closed:
                return
            self._counter += 1
            heapq.heappush(self._queue, (deliver_at, self._counter, data, addr))
            self._cond.notify()

    def _worker(self) -> None:
        while True:
            with self._cond:
                while not self._queue and not self._closed:
                    self._cond.wait()
                if self._closed and not self._queue:
                    return
                deliver_at, _, _, _ = self._queue[0]
                wait_time = deliver_at - time.perf_counter()
                if wait_time > 0.002:
                    self._cond.wait(timeout=wait_time - 0.0015)
                    continue
                if wait_time > 0:
                    # Cho not khoang ngan cho dung thoi diem giao goi
                    pass
                deliver_at, _, data, addr = heapq.heappop(self._queue)

            # Can chinh chinh xac thoi diem gui
            remaining = deliver_at - time.perf_counter()
            if remaining > 0:
                precise_sleep(remaining)

            try:
                self._sock.sendto(data, addr)
            except OSError:
                # Socket co the da dong khi ket thuc phien
                pass

    def flush(self, timeout: float = 1.0) -> None:
        """Cho tat ca cac goi dang trong hang doi tre duoc gui di."""
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            with self._cond:
                if not self._queue:
                    return
            time.sleep(0.002)

    def close(self, wait_flush: bool = False) -> None:
        """Dong luong gia lap tre."""
        if wait_flush:
            self.flush()
        with self._cond:
            self._closed = True
            if not wait_flush:
                self._queue.clear()
            self._cond.notify_all()
        self._thread.join(timeout=1.0)
