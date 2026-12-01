from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from enum import Enum
import logging
import signal
from typing import Any, AsyncIterator, Callable

from bleak import BleakClient, BleakScanner

from govee_watch.config import settings
from govee_watch.controller import BleWriteError, resolve_target, send_packets_with_attempts
from govee_watch.logging_utils import configure_logging, log_event
from govee_watch.presence import PresenceDebouncer, PresenceStore, log_unknown_device
from govee_watch.protocol import (
    build_brightness_packet,
    build_color_packet,
    build_power_packet,
    build_white_packet,
    parse_hex_color,
    parse_white_temp,
)
from govee_watch.registry import DeviceRegistry, load_registry

logger = logging.getLogger("govee_watch.service")
RETENTION_INTERVAL_SECONDS = 86400.0
UNKNOWN_LOG_DEBOUNCE_SECONDS = 300.0


class RadioState(str, Enum):
    IDLE = "idle"
    SCANNING = "scanning"
    WRITING = "writing"


class GoveeService:
    """Single-owner BLE service with callback scanner, serialized writes, and periodic pruning."""

    def __init__(
        self,
        *,
        registry: DeviceRegistry | None = None,
        store: PresenceStore | None = None,
        lock_timeout: float | None = None,
        write_interval_seconds: float | None = None,
        retention_interval_seconds: float = RETENTION_INTERVAL_SECONDS,
        retries: int | None = None,
        backoff: float | None = None,
        scanner_factory: Callable[..., Any] = BleakScanner,
        client_factory: Callable[..., Any] = BleakClient,
    ) -> None:
        self.registry = registry if registry is not None else load_registry()
        self.store = store if store is not None else PresenceStore()
        self.write_interval_seconds = (
            write_interval_seconds
            if write_interval_seconds is not None
            else settings.presence_write_interval
        )
        self.debouncer = PresenceDebouncer(
            self.store,
            write_interval_seconds=self.write_interval_seconds,
        )
        self.lock_timeout = (
            lock_timeout if lock_timeout is not None else settings.radio_lock_timeout
        )
        self.retention_interval_seconds = retention_interval_seconds
        self.retries = retries
        self.backoff = backoff
        self.scanner_factory = scanner_factory
        self.client_factory = client_factory

        self.state: RadioState = RadioState.IDLE
        self.power_state: dict[str, bool] = {}
        self._radio_lock = asyncio.Lock()
        self._scanner: Any = None
        self._running = False
        self._stop_event = asyncio.Event()
        self._retention_task: asyncio.Task[None] | None = None
        self._flush_task: asyncio.Task[None] | None = None
        self._unknown_last_logged: dict[str, datetime] = {}

    @asynccontextmanager
    async def _acquire_radio(self, target_state: RadioState) -> AsyncIterator[None]:
        try:
            await asyncio.wait_for(self._radio_lock.acquire(), timeout=self.lock_timeout)
        except TimeoutError as exc:
            log_event(
                logger,
                logging.ERROR,
                "Radio lock acquisition timed out",
                requested_state=target_state.value,
                current_state=self.state.value,
                timeout=self.lock_timeout,
            )
            raise TimeoutError(
                f"Timed out after {self.lock_timeout}s waiting for BLE radio lock"
            ) from exc

        self.state = target_state
        try:
            yield
        finally:
            self.state = RadioState.SCANNING if self._scanner is not None else RadioState.IDLE
            self._radio_lock.release()

    def _is_govee_candidate(self, address: str, adv_name: str) -> bool:
        if self.registry.get_by_mac(address) is not None:
            return True
        upper = adv_name.upper()
        return any(model in upper for model in settings.target_models) or "GOVEE" in upper

    def _on_detection(self, device: Any, adv: Any) -> None:
        address = str(device.address).upper()
        adv_name = device.name or getattr(adv, "local_name", None) or "Unknown"
        if not self._is_govee_candidate(address, adv_name):
            return

        rssi = getattr(adv, "rssi", None)
        self.debouncer.observe(address, rssi, adv_name)

        if self.registry.get_by_mac(address) is None:
            now = datetime.now(timezone.utc)
            last = self._unknown_last_logged.get(address)
            if last is None or (now - last).total_seconds() >= UNKNOWN_LOG_DEBOUNCE_SECONDS:
                mfg = dict(getattr(adv, "manufacturer_data", {}) or {})
                log_unknown_device(address, adv_name, rssi, mfg, seen_at=now)
                self._unknown_last_logged[address] = now

    async def _start_scanner_unlocked(self) -> None:
        if self._scanner is not None:
            return
        scanner = self.scanner_factory(detection_callback=self._on_detection)
        await scanner.start()
        self._scanner = scanner
        self.state = RadioState.SCANNING

    async def _stop_scanner_unlocked(self) -> None:
        if self._scanner is None:
            return
        scanner = self._scanner
        self._scanner = None
        try:
            await scanner.stop()
        except Exception as exc:
            log_event(
                logger,
                logging.WARNING,
                "Error stopping BLE scanner",
                step="stop_scanner",
                reason=str(exc),
            )

    async def start(self) -> None:
        """Start the callback BLE scanner, presence flush loop, and retention pruning loop."""
        if self._running:
            return
        self._running = True
        self._stop_event.clear()

        pruned = self.store.prune_old_samples(settings.retention_days)
        log_event(
            logger,
            logging.INFO,
            "Service starting",
            devices=len(self.registry.list_devices()),
            groups=len(self.registry.list_groups()),
            pruned_samples=pruned,
        )

        async with self._acquire_radio(RadioState.SCANNING):
            await self._start_scanner_unlocked()

        self._retention_task = asyncio.create_task(self._retention_loop())
        self._flush_task = asyncio.create_task(self._flush_loop())

    async def _retention_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.retention_interval_seconds,
                )
                break
            except TimeoutError:
                deleted = self.store.prune_old_samples(settings.retention_days)
                log_event(
                    logger,
                    logging.INFO,
                    "Periodic retention pruning completed",
                    deleted_samples=deleted,
                    retention_days=settings.retention_days,
                )

    async def _flush_loop(self) -> None:
        interval = max(1.0, float(self.write_interval_seconds))
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except TimeoutError:
                flushed = self.debouncer.flush()
                if flushed > 0:
                    log_event(
                        logger,
                        logging.INFO,
                        "Presence telemetry flushed",
                        flushed_devices=flushed,
                    )

    async def shutdown(self) -> None:
        """Stop scanner, cancel background loops, flush debounced presence, and exit."""
        if not self._running and self._scanner is None:
            self.debouncer.flush()
            return

        log_event(logger, logging.INFO, "Service shutting down")
        self._running = False
        self._stop_event.set()

        for task in (self._retention_task, self._flush_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._retention_task = None
        self._flush_task = None

        try:
            async with self._acquire_radio(RadioState.IDLE):
                await self._stop_scanner_unlocked()
        except TimeoutError:
            await self._stop_scanner_unlocked()

        flushed = self.debouncer.flush()
        self.state = RadioState.IDLE
        log_event(logger, logging.INFO, "Service shutdown complete", flushed_devices=flushed)

    async def _write_device_packets(self, mac: str, packets: list[bytes]) -> int:
        async with self._acquire_radio(RadioState.WRITING):
            await self._stop_scanner_unlocked()
            try:
                _, attempts = await send_packets_with_attempts(
                    mac,
                    packets,
                    registry=self.registry,
                    retries=self.retries,
                    backoff=self.backoff,
                    client_factory=self.client_factory,
                )
                return attempts
            finally:
                if self._running:
                    await self._start_scanner_unlocked()

    async def execute_power(self, target: str, turn_on: bool) -> tuple[str, str]:
        """Serialize a power command through the radio lock."""
        record = self.registry.resolve(target)
        mac, _, profile = resolve_target(target, registry=self.registry)
        packet = build_power_packet(turn_on, profile=profile)
        await self._write_device_packets(mac, [packet])
        self.power_state[mac] = turn_on
        name = record.name if record is not None else mac
        return mac, name

    async def execute_white(
        self,
        target: str,
        temperature: str | int,
        brightness: int | None = None,
    ) -> tuple[str, str, int]:
        """Serialize a white-temperature command through the radio lock."""
        record = self.registry.resolve(target)
        mac, _, profile = resolve_target(target, registry=self.registry)
        kelvin = parse_white_temp(temperature)
        packets = [build_white_packet(kelvin, profile=profile)]
        if brightness is not None:
            packets.append(build_brightness_packet(brightness, profile=profile))
        await self._write_device_packets(mac, packets)
        name = record.name if record is not None else mac
        return mac, name, kelvin

    async def execute_color(
        self,
        target: str,
        hex_color: str,
        brightness: int | None = None,
    ) -> tuple[str, str]:
        """Serialize a color (and optional brightness) command through the radio lock."""
        record = self.registry.resolve(target)
        mac, _, profile = resolve_target(target, registry=self.registry)
        r, g, b = parse_hex_color(hex_color)
        packets = [build_color_packet(r, g, b, profile=profile)]
        if brightness is not None:
            packets.append(build_brightness_packet(brightness, profile=profile))
        await self._write_device_packets(mac, packets)
        name = record.name if record is not None else mac
        return mac, name

    async def execute_white(
        self,
        target: str,
        temperature: str | int,
        brightness: int | None = None,
    ) -> tuple[str, str, int]:
        """Serialize a white-temperature command through the radio lock."""
        record = self.registry.resolve(target)
        mac, _, profile = resolve_target(target, registry=self.registry)
        kelvin = parse_white_temp(temperature)
        packets = [build_white_packet(kelvin, profile=profile)]
        if brightness is not None:
            packets.append(build_brightness_packet(brightness, profile=profile))
        await self._write_device_packets(mac, packets)
        name = record.name if record is not None else mac
        return mac, name, kelvin

    async def _run_group_packets(
        self,
        group_name: str,
        build_for_profile: Callable[[Any], list[bytes]],
        *,
        power_update: bool | None = None,
    ) -> dict[str, Any]:
        group = self.registry.get_group(group_name)
        if group is None:
            raise KeyError(f"Group '{group_name}' not found")

        results: list[dict[str, Any]] = []
        for mac in group.macs:
            record = self.registry.get_by_mac(mac)
            dev_name = record.name if record is not None else mac
            try:
                resolved_mac, _, profile = resolve_target(mac, registry=self.registry)
                packets = build_for_profile(profile)
                attempts = await self._write_device_packets(resolved_mac, packets)
                if power_update is not None:
                    self.power_state[resolved_mac] = power_update
                results.append(
                    {
                        "mac": resolved_mac,
                        "name": dev_name,
                        "ok": True,
                        "error": None,
                        "attempts": attempts,
                    }
                )
            except BleWriteError as exc:
                results.append(
                    {
                        "mac": mac,
                        "name": dev_name,
                        "ok": False,
                        "error": str(exc),
                        "attempts": exc.attempts,
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "mac": mac,
                        "name": dev_name,
                        "ok": False,
                        "error": str(exc),
                        "attempts": 1,
                    }
                )

        return {
            "group": group.name,
            "ok": all(item["ok"] for item in results),
            "results": results,
        }

    async def execute_group_power(self, group_name: str, turn_on: bool) -> dict[str, Any]:
        """Attempt a power command for every device in a group (best effort)."""
        return await self._run_group_packets(
            group_name,
            lambda profile: [build_power_packet(turn_on, profile=profile)],
            power_update=turn_on,
        )

    async def execute_group_color(
        self,
        group_name: str,
        hex_color: str,
        brightness: int | None = None,
    ) -> dict[str, Any]:
        """Attempt a color command for every device in a group (best effort)."""
        r, g, b = parse_hex_color(hex_color)

        def _build(profile: Any) -> list[bytes]:
            pkts = [build_color_packet(r, g, b, profile=profile)]
            if brightness is not None:
                pkts.append(build_brightness_packet(brightness, profile=profile))
            return pkts

        return await self._run_group_packets(group_name, _build)

    async def execute_group_white(
        self,
        group_name: str,
        temperature: str | int,
        brightness: int | None = None,
    ) -> dict[str, Any]:
        """Attempt a white-temperature command for every device in a group."""
        kelvin = parse_white_temp(temperature)

        def _build(profile: Any) -> list[bytes]:
            pkts = [build_white_packet(kelvin, profile=profile)]
            if brightness is not None:
                pkts.append(build_brightness_packet(brightness, profile=profile))
            return pkts

        return await self._run_group_packets(group_name, _build)

    def list_groups(self) -> list[dict[str, Any]]:
        """Return configured device groups."""
        return [
            {
                "name": grp.name,
                "label": grp.display_name,
                "macs": list(grp.macs),
            }
            for grp in self.registry.list_groups()
        ]

    def list_device_statuses(self) -> list[dict[str, Any]]:
        """Return merged registry + live presence state for all registered devices."""
        results: list[dict[str, Any]] = []
        for dev in self.registry.list_devices():
            threshold = dev.away_seconds if dev.away_seconds is not None else settings.away_seconds
            pres = self.debouncer.get_live_status(dev.mac, away_seconds=threshold)
            results.append(
                {
                    "name": dev.name,
                    "mac": dev.mac,
                    "model": dev.model,
                    "role": dev.role,
                    "location": dev.location,
                    "controllable": dev.controllable,
                    "last_seen": pres["last_seen"] if pres else None,
                    "last_rssi": pres["last_rssi"] if pres else None,
                    "avg_rssi": pres["avg_rssi"] if pres else None,
                    "ad_count": pres["ad_count"] if pres else 0,
                    "is_present": pres["is_present"] if pres else False,
                    "power_state": self.power_state.get(dev.mac),
                }
            )
        return results

    def get_device_status(self, mac_or_name: str) -> dict[str, Any] | None:
        """Return status for one registered device by MAC or name."""
        record = self.registry.resolve(mac_or_name)
        if record is None:
            return None
        for item in self.list_device_statuses():
            if item["mac"] == record.mac:
                return item
        return None


async def _serve() -> None:
    import uvicorn
    from govee_watch.api import create_app

    configure_logging()
    service = GoveeService()
    app = create_app(service)

    config = uvicorn.Config(
        app,
        host=settings.api_host,
        port=settings.api_port,
        log_level="warning",
    )
    server = uvicorn.Server(config)

    def _handle_signal(signum: int, _frame: Any) -> None:
        log_event(logger, logging.INFO, "Received shutdown signal", signal=signum)
        server.should_exit = True

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _handle_signal)

    await service.start()
    try:
        await server.serve()
    finally:
        await service.shutdown()


def main() -> None:
    asyncio.run(_serve())


if __name__ == "__main__":
    main()
