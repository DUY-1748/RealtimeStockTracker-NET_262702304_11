from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any


MAX_SAFE_FRAME_BYTES = 10 * 1024 * 1024  # 10 MB


class ProtocolError(Exception):
    """Lỗi ở tầng framing hoặc dữ liệu đầu vào."""


@dataclass(frozen=True)
class AppConfig:
    app_name: str
    host: str
    port: int
    timeout_sec: float
    max_frame_bytes: int
    framing_mode: str
    allowed_types: tuple[str, ...]


# ---------------- 1. FRAMING ----------------
# Length-prefixed: [4 bytes big-endian uint32 length][payload bytes]

def encode_frame(payload: bytes, max_frame_bytes: int = 65536) -> bytes:
    if not isinstance(payload, (bytes, bytearray)):
        raise ProtocolError("payload phải là bytes")
    size = len(payload)
    if size == 0:
        raise ProtocolError("payload không được rỗng")
    if size > max_frame_bytes:
        raise ProtocolError(f"payload vượt quá giới hạn ({size} > {max_frame_bytes})")
    return struct.pack("!I", size) + bytes(payload)


def try_decode_frame(buffer: bytearray, max_frame_bytes: int = 65536) -> tuple[bytes | None, bool]:
    """
    Trả về (payload_or_none, consumed).
    - Nếu chưa đủ header hoặc chưa đủ body: (None, False)
    - Nếu tách được 1 frame: (payload, True) và xóa frame đó khỏi buffer.
    """
    if len(buffer) < 4:
        return None, False

    (length,) = struct.unpack("!I", buffer[:4])
    if length == 0 or length > min(max_frame_bytes, MAX_SAFE_FRAME_BYTES):
        raise ProtocolError(f"Độ dài frame không hợp lệ: {length}")

    total_len = 4 + length
    if len(buffer) < total_len:
        return None, False

    payload = bytes(buffer[4:total_len])
    del buffer[:total_len]
    return payload, True


# ---------------- 2. VALIDATE INPUT ----------------

def validate_config_dict(raw: dict[str, Any]) -> AppConfig:
    if not isinstance(raw, dict):
        raise ProtocolError("Config phải là JSON object")

    app_name = str(raw.get("app_name", "")).strip()
    if not app_name:
        raise ProtocolError("app_name không được rỗng")

    host = str(raw.get("host", "")).strip()
    if not host:
        raise ProtocolError("host không được rỗng")

    port = raw.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        raise ProtocolError("port phải là số nguyên trong khoảng 1..65535")

    timeout_sec = raw.get("timeout_sec", 5.0)
    if not isinstance(timeout_sec, (int, float)) or isinstance(timeout_sec, bool) or timeout_sec <= 0:
        raise ProtocolError("timeout_sec phải > 0")

    max_frame_bytes = raw.get("max_frame_bytes", 65536)
    if (
        not isinstance(max_frame_bytes, int)
        or isinstance(max_frame_bytes, bool)
        or not (16 <= max_frame_bytes <= MAX_SAFE_FRAME_BYTES)
    ):
        raise ProtocolError(f"max_frame_bytes phải trong khoảng 16..{MAX_SAFE_FRAME_BYTES}")

    framing_mode = str(raw.get("framing_mode", "length_prefixed")).strip().lower()
    if framing_mode not in {"length_prefixed", "newline"}:
        raise ProtocolError("framing_mode chỉ hỗ trợ length_prefixed hoặc newline")

    raw_types = raw.get("allowed_types")
    if not isinstance(raw_types, list) or not raw_types:
        raise ProtocolError("allowed_types phải là danh sách không rỗng")
    allowed_types = tuple(str(t).strip().lower() for t in raw_types if str(t).strip())
    if not allowed_types:
        raise ProtocolError("allowed_types không có giá trị hợp lệ")

    return AppConfig(
        app_name=app_name,
        host=host,
        port=port,
        timeout_sec=float(timeout_sec),
        max_frame_bytes=max_frame_bytes,
        framing_mode=framing_mode,
        allowed_types=allowed_types,
    )


def validate_message(msg: Any, cfg: AppConfig) -> dict[str, Any]:
    """Validate payload JSON sau khi đã bóc frame."""
    if not isinstance(msg, dict):
        raise ProtocolError("Message phải là JSON object")

    msg_type = msg.get("type")
    if not isinstance(msg_type, str) or not msg_type.strip():
        raise ProtocolError("Thiếu hoặc sai kiểu trường 'type'")
    normalized_type = msg_type.strip().lower()
    if normalized_type not in cfg.allowed_types:
        raise ProtocolError(f"Loại message không được phép: {normalized_type}")

    seq = msg.get("seq", 0)
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
        raise ProtocolError("Trường 'seq' phải là số nguyên >= 0")

    return {
        "type": normalized_type,
        "seq": seq,
        "data": msg.get("data"),
    }


# ---------------- 3. CONFIG LOADER ----------------

def load_config(path: str | Path) -> AppConfig:
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise ProtocolError(f"Không tìm thấy file config: {cfg_path}")
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"Config JSON lỗi cú pháp: {exc}") from exc
    return validate_config_dict(data)


# ---------------- DEMO CHẠY THỬ ----------------
if __name__ == "__main__":
    cfg = load_config("config.example.json")

    m1 = json.dumps({"type": "ping", "seq": 1, "data": None}).encode("utf-8")
    m2 = json.dumps({"type": "data", "seq": 2, "data": {"msg": "hello"}}).encode("utf-8")

    # Giả lập TCP stream bị chia nhỏ / dính gói
    wire = encode_frame(m1, cfg.max_frame_bytes) + encode_frame(m2, cfg.max_frame_bytes)
    buf = bytearray()
    for i in range(0, len(wire), 5):
        buf.extend(wire[i : i + 5])
        while True:
            payload, ok = try_decode_frame(buf, cfg.max_frame_bytes)
            if not ok:
                break
            parsed = json.loads(payload.decode("utf-8"))
            clean = validate_message(parsed, cfg)
            print("Nhận hợp lệ:", clean)