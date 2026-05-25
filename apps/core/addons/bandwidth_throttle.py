"""
Bandwidth throttle + packet loss addon for mitmproxy.
Hot-reloadable: polls a JSON config file every ~1 second.
Algorithm: token bucket with time-sliced ticks (from D:\\code\\mexdin_mitm_throttle.py).
Limits bandwidth via blocking sleep in request()/response() hooks.
Does NOT modify packet content or headers.
"""
import json
import os
import time
import random
import threading
import logging

from mitmproxy import ctx, http

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024  # max bytes per simulated packet


class BandwidthThrottler:
    """
    mitmproxy addon: bandwidth throttling + packet loss simulation.
    Config is read from a JSON file (path set via `throttle_config_path` option).

    Config JSON format:
    {
        "enabled": true,
        "upload_kbps": 100,
        "download_kbps": 200,
        "packet_loss_enabled": false,
        "upload_loss_rate": 0.0,
        "download_loss_rate": 0.0,
        "shape_tick_ms": 50,
        "shape_burst_kb": 0
    }
    """

    def __init__(self):
        self.config_path = None
        self.enabled = False
        self.upload_kbps = 0
        self.download_kbps = 0
        self.packet_loss_enabled = False
        self.upload_loss_rate = 0.0
        self.download_loss_rate = 0.0
        self.shape_tick_ms = 50
        self.shape_burst_kb = 0
        self._stop = threading.Event()
        self._thread = None

    # ── mitmproxy lifecycle ──

    def load(self, loader):
        loader.add_option(
            name="throttle_config_path",
            typespec=str,
            default="",
            help="Path to throttle config JSON file",
        )

    @property
    def _status_path(self):
        return self.config_path.replace('.json', '_status.json') if self.config_path else None

    def running(self):
        self.config_path = ctx.options.throttle_config_path
        if not self.config_path:
            logger.warning("bandwidth_throttle: no config path set, disabled")
            return
        logger.info(f"bandwidth_throttle: watching {self.config_path}")
        self._load_config()
        self._clear_status()
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()

    def done(self):
        self._stop.set()
        self.enabled = False
        self._clear_status()

    # ── hooks ──

    def request(self, flow: http.HTTPFlow) -> None:
        if not self.enabled or self.upload_kbps <= 0:
            return
        body_size = len(flow.request.raw_content) if flow.request.raw_content else 0
        if body_size > 0:
            self._shape_bytes(body_size, "REQUEST", flow)

    def response(self, flow: http.HTTPFlow) -> None:
        if not self.enabled or self.download_kbps <= 0:
            return
        body_size = len(flow.response.raw_content) if flow.response.raw_content else 0
        if body_size > 0:
            self._shape_bytes(body_size, "RESPONSE", flow)

    # ── token bucket shaping ──

    def _shape_bytes(self, total_bytes: int, direction: str, flow: http.HTTPFlow) -> None:
        """
        Token bucket bandwidth shaping + packet loss simulation.
        Each tick re-reads instance variables (updated by polling thread) for hot-switch.
        """
        tick_s = self.shape_tick_ms / 1000.0
        start = time.monotonic()
        bytes_sent = 0.0
        packets_total = 0
        packets_dropped = 0

        # Initial rate
        kbps = self.upload_kbps if direction == "REQUEST" else self.download_kbps
        kbs = kbps / 8.0  # Kbps -> KB/s

        # Token bucket capacity
        if self.shape_burst_kb > 0:
            bucket_capacity = float(self.shape_burst_kb * 1024)
        else:
            bucket_capacity = kbs * 1024.0 * tick_s * 2.0

        tokens = bucket_capacity  # start full

        # Packet loss rate
        loss_rate = 0.0
        if self.packet_loss_enabled:
            loss_rate = self.upload_loss_rate if direction == "REQUEST" else self.download_loss_rate

        logger.info(
            f"[THROTTLE-START] {direction} bytes={total_bytes} "
            f"limit={kbps}Kbps loss_rate={loss_rate:.2%} "
            f"url={flow.request.pretty_url}"
        )

        url = flow.request.pretty_url
        last_status_at = start

        while bytes_sent < total_bytes:
            # ── Dynamic re-read for hot-switch ──
            if not self.enabled:
                logger.info(f"[THROTTLE-DYNAMIC-OFF] {direction}")
                self._clear_status()
                break

            kbps = self.upload_kbps if direction == "REQUEST" else self.download_kbps
            if kbps <= 0:
                logger.info(f"[THROTTLE-DYNAMIC-UNLIMITED] {direction}")
                self._clear_status()
                break

            kbs = kbps / 8.0
            refill = kbs * 1024.0 * tick_s

            if self.shape_burst_kb > 0:
                bucket_capacity = float(self.shape_burst_kb * 1024)
            else:
                bucket_capacity = max(refill * 2.0, 1.0)

            tokens = min(bucket_capacity, tokens + refill)

            if tokens <= 0:
                time.sleep(tick_s)
                continue

            # Re-read loss rate for hot-switch
            if self.packet_loss_enabled:
                loss_rate = self.upload_loss_rate if direction == "REQUEST" else self.download_loss_rate
            else:
                loss_rate = 0.0

            allowance = min(tokens, total_bytes - bytes_sent)
            packets_this_tick = max(1, int(allowance / CHUNK_SIZE))

            for _ in range(packets_this_tick):
                if bytes_sent >= total_bytes:
                    break

                packets_total += 1

                # Packet loss simulation
                if loss_rate > 0 and random.random() < loss_rate:
                    packets_dropped += 1
                    time.sleep(tick_s * 0.1)  # simulate timeout
                    continue

                send_bytes = min(CHUNK_SIZE, total_bytes - bytes_sent)
                bytes_sent += send_bytes
                tokens -= send_bytes

            # Write progress status every ~200ms
            now = time.monotonic()
            if now - last_status_at >= 0.2:
                elapsed = now - start
                data = self._status_data(
                    direction, total_bytes, bytes_sent,
                    packets_total, packets_dropped, elapsed, url, kbps,
                )
                self._write_status(data)
                last_status_at = now

            if bytes_sent < total_bytes:
                time.sleep(tick_s)

        elapsed = time.monotonic() - start
        self._clear_status()
        effective_kbs = (total_bytes / 1024.0 / elapsed) if elapsed > 0 else 0
        actual_loss = packets_dropped / packets_total if packets_total > 0 else 0

        logger.info(
            f"[THROTTLE-END] {direction} bytes={total_bytes} elapsed={elapsed:.3f}s "
            f"effective={effective_kbs * 8:.1f}Kbps packets={packets_total} "
            f"dropped={packets_dropped} loss={actual_loss:.2%} "
            f"url={url}"
        )

    # ── status file ──

    def _status_data(self, direction, total_bytes, bytes_sent, packets_total,
                     packets_dropped, elapsed, url, kbps):
        effective = (bytes_sent / 1024.0 / elapsed) * 8 if elapsed > 0 else 0
        loss = packets_dropped / packets_total if packets_total > 0 else 0
        return {
            "active": True,
            "direction": direction,
            "total_bytes": int(total_bytes),
            "bytes_sent": int(bytes_sent),
            "progress_pct": round(bytes_sent / total_bytes * 100, 1) if total_bytes > 0 else 0,
            "current_kbps": kbps,
            "effective_kbps": round(effective, 1),
            "packets_total": packets_total,
            "packets_dropped": packets_dropped,
            "loss_rate": round(loss, 4),
            "elapsed_s": round(elapsed, 2),
            "url": url,
        }

    def _write_status(self, data):
        if not self._status_path:
            return
        try:
            os.makedirs(os.path.dirname(self._status_path), exist_ok=True)
            tmp = self._status_path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._status_path)
        except (OSError, PermissionError):
            pass

    def _clear_status(self):
        if not self._status_path:
            return
        try:
            if os.path.exists(self._status_path):
                os.remove(self._status_path)
        except (OSError, PermissionError):
            pass

    # ── config polling ──

    def _poll(self):
        while not self._stop.is_set():
            self._load_config()
            self._stop.wait(1.0)

    def _load_config(self):
        try:
            if not os.path.isfile(self.config_path):
                if self.enabled:
                    self.enabled = False
                return
            with open(self.config_path, 'r') as f:
                cfg = json.load(f)

            self.enabled = cfg.get('enabled', False)
            self.upload_kbps = int(cfg.get('upload_kbps', 0))
            self.download_kbps = int(cfg.get('download_kbps', 0))
            self.packet_loss_enabled = cfg.get('packet_loss_enabled', False)
            self.upload_loss_rate = float(cfg.get('upload_loss_rate', 0.0))
            self.download_loss_rate = float(cfg.get('download_loss_rate', 0.0))
            self.shape_tick_ms = max(10, int(cfg.get('shape_tick_ms', 50)))
            self.shape_burst_kb = max(0, int(cfg.get('shape_burst_kb', 0)))

        except (json.JSONDecodeError, OSError, PermissionError, ValueError) as e:
            logger.warning(f"bandwidth_throttle: config error: {e}")


addons = [BandwidthThrottler()]
