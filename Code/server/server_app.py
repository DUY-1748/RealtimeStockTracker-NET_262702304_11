from __future__ import annotations

import json
import random
import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from Code.server.logger import sanitize_log_text, setup_logger

# Fallback framing (4-byte big-endian length + UTF-8 JSON) nếu shared/protocol.py chưa có
try:
    from Code.shared.protocol import pack_message, recv_message  # type: ignore
except ImportError:

    def pack_message(payload: dict[str, Any]) -> bytes:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return struct.pack("!I", len(raw)) + raw

    def _recv_exact(conn: socket.socket, size: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            part = conn.recv(size - len(chunks))
            if not part:
                raise ConnectionError("Peer closed connection")
            chunks.extend(part)
        return bytes(chunks)

    def recv_message(conn: socket.socket) -> dict[str, Any]:
        header = _recv_exact(conn, 4)
        (length,) = struct.unpack("!I", header)
        if length <= 0 or length > 1_048_576:
            raise ValueError(f"Invalid frame length: {length}")
        body = _recv_exact(conn, length)
        data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Payload must be a JSON object")
        return data


class FallbackGenerator:
    """Generator dự phòng để test Server độc lập trước khi generator.py merge."""

    def __init__(self, symbols: list[str] | None = None) -> None:
        self._lock = threading.Lock()
        self.symbols = symbols or ["VNM", "FPT", "HPG", "MWG", "VCB"]
        self.prices: dict[str, float] = {
            sym: round(50.0 + idx * 12.5, 2) for idx, sym in enumerate(self.symbols)
        }

    def set_symbol_count(self, count: int) -> None:
        with self._lock:
            count = max(1, min(count, 50))
            base = ["VNM", "FPT", "HPG", "MWG", "VCB", "TCB", "MBB", "STB", "SSI", "VIC"]
            while len(base) < count:
                base.append(f"STK{len(base) + 1:02d}")
            self.symbols = base[:count]
            for idx, sym in enumerate(self.symbols):
                self.prices.setdefault(sym, round(30.0 + idx * 5.0, 2))

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            now = time.strftime("%H:%M:%S")
            return [
                {"symbol": s, "price": self.prices[s], "change_pct": 0.0, "time": now}
                for s in self.symbols
            ]

    def next_ticks(self) -> list[dict[str, Any]]:
        with self._lock:
            now = time.strftime("%H:%M:%S")
            ticks: list[dict[str, Any]] = []
            for sym in self.symbols:
                old = self.prices[sym]
                pct = round(random.uniform(-1.5, 1.5), 2)
                new_price = max(1.0, round(old * (1.0 + pct / 100.0), 2))
                self.prices[sym] = new_price
                ticks.append(
                    {
                        "symbol": sym,
                        "price": new_price,
                        "change_pct": pct,
                        "time": now,
                    }
                )
            return ticks


@dataclass
class ClientSession:
    client_id: int
    conn: socket.socket
    addr: tuple[str, int]
    send_lock: threading.Lock

    def send(self, payload: dict[str, Any]) -> None:
        frame = pack_message(payload)
        with self.send_lock:
            self.conn.sendall(frame)

    def close(self) -> None:
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except OSError:
            pass


class StockTcpServer:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9009,
        tick_interval: float = 1.0,
        generator: Any = None,
        on_control: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.tick_interval = max(0.1, float(tick_interval))
        self.generator = generator or FallbackGenerator()
        self.on_control = on_control

        self.logger = setup_logger()
        self._server_sock: Optional[socket.socket] = None
        self._stop_event = threading.Event()
        self._clients_lock = threading.Lock()
        self._clients: dict[int, ClientSession] = {}
        self._next_client_id = 0

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(1.0)
        sock.bind((self.host, self.port))
        sock.listen(64)
        self._server_sock = sock

        self.logger.info("Server TCP đang lắng nghe tại %s:%d (nhịp %.2fs)", self.host, self.port, self.tick_interval)

        threading.Thread(target=self._accept_loop, name="AcceptThread", daemon=True).start()
        threading.Thread(target=self._broadcast_loop, name="BroadcastThread", daemon=True).start()

    def stop(self) -> None:
        if self._stop_event.is_set():
            return
        self.logger.info("Đang dừng Server TCP...")
        self._stop_event.set()

        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass

        with self._clients_lock:
            sessions = list(self._clients.values())
            self._clients.clear()

        for session in sessions:
            session.close()
        self.logger.info("Server TCP đã dừng.")

    def _accept_loop(self) -> None:
        assert self._server_sock is not None
        while not self._stop_event.is_set():
            try:
                conn, addr = self._server_sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break

            with self._clients_lock:
                self._next_client_id += 1
                client_id = self._next_client_id
                session = ClientSession(
                    client_id=client_id,
                    conn=conn,
                    addr=(addr[0], int(addr[1])),
                    send_lock=threading.Lock(),
                )
                self._clients[client_id] = session

            self.logger.info("Client #%d kết nối từ %s:%d", client_id, session.addr[0], session.addr[1])
            threading.Thread(
                target=self._client_rx_loop,
                args=(session,),
                name=f"ClientRX-{client_id}",
                daemon=True,
            ).start()

            try:
                snap_items = (
                    self.generator.snapshot()
                    if hasattr(self.generator, "snapshot")
                    else self.generator.next_snapshot()
                )
                session.send({"type": "SNAPSHOT", "items": snap_items})
            except Exception as exc:
                self.logger.warning("Gửi SNAPSHOT lỗi cho Client #%d: %s", client_id, sanitize_log_text(str(exc)))
                self._remove_client(client_id)

    def _client_rx_loop(self, session: ClientSession) -> None:
        session.conn.settimeout(None)
        try:
            while not self._stop_event.is_set():
                msg = recv_message(session.conn)
                msg_type = msg.get("type")
                if msg_type == "CONTROL":
                    self._handle_control(session, msg)
                else:
                    session.send({"type": "ERROR", "message": f"Unsupported message type: {msg_type}"})
        except (ConnectionError, OSError, ValueError, json.JSONDecodeError) as exc:
            self.logger.warning(
                "Client #%d ngắt kết nối/lỗi giao thức: %s",
                session.client_id,
                sanitize_log_text(str(exc)),
            )
        finally:
            self._remove_client(session.client_id)

    def _handle_control(self, session: ClientSession, msg: dict[str, Any]) -> None:
        action = msg.get("action")
        if action == "set_interval":
            try:
                new_interval = float(msg.get("interval", self.tick_interval))
                if not (0.1 <= new_interval <= 10.0):
                    raise ValueError("interval out of range [0.1, 10.0]")
                self.tick_interval = new_interval
                self.logger.info("Client #%d đổi tick_interval -> %.2fs", session.client_id, self.tick_interval)
            except (TypeError, ValueError) as exc:
                session.send({"type": "ERROR", "message": str(exc)})
                return
        elif action == "set_symbol_count" and hasattr(self.generator, "set_symbol_count"):
            try:
                count = int(msg.get("count", 5))
                self.generator.set_symbol_count(count)
                self.logger.info("Client #%d đổi số mã -> %d", session.client_id, count)
            except (TypeError, ValueError) as exc:
                session.send({"type": "ERROR", "message": str(exc)})
                return

        if self.on_control is not None:
            self.on_control(msg)

    def _broadcast_loop(self) -> None:
        while not self._stop_event.is_set():
            time.sleep(self.tick_interval)
            if self._stop_event.is_set():
                break

            with self._clients_lock:
                sessions = list(self._clients.values())
            if not sessions:
                continue

            ticks = (
                self.generator.next_ticks()
                if hasattr(self.generator, "next_ticks")
                else self.generator.next_tick()
            )
            payload = {"type": "TICK_UPDATE", "items": ticks}

            dead_ids: list[int] = []
            for session in sessions:
                try:
                    session.send(payload)
                except (ConnectionError, OSError) as exc:
                    self.logger.warning(
                        "Broadcast lỗi tới Client #%d, cô lập & đóng kết nối: %s",
                        session.client_id,
                        sanitize_log_text(str(exc)),
                    )
                    dead_ids.append(session.client_id)

            for cid in dead_ids:
                self._remove_client(cid)

    def _remove_client(self, client_id: int) -> None:
        with self._clients_lock:
            session = self._clients.pop(client_id, None)
        if session is not None:
            session.close()
            self.logger.info("Đã giải phóng Client #%d", client_id)


def main() -> None:
    server = StockTcpServer(host="127.0.0.1", port=9009, tick_interval=1.0)
    server.start()
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        server.stop()


if __name__ == "__main__":
    main()