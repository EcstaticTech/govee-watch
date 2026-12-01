import asyncio
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from govee_watch.api import create_app
from govee_watch.presence import PresenceDebouncer, PresenceStore
from govee_watch.registry import DeviceRecord, DeviceRegistry
from govee_watch.service import GoveeService, RadioState


class _FakeScanner:
    instances: list["_FakeScanner"] = []

    def __init__(self, detection_callback=None) -> None:
        self.callback = detection_callback
        self.started = False
        self.stopped = False
        type(self).instances.append(self)

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


class _FakeClient:
    written: list[tuple[str, str, bytes]] = []

    def __init__(self, address: str, timeout: float = 10.0) -> None:
        self.address = address
        self.is_connected = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def write_gatt_char(self, char_uuid: str, packet: bytes, response: bool = False) -> None:
        type(self).written.append((self.address, char_uuid, packet))


class TestServiceAndApi(unittest.TestCase):
    def test_debouncer_throttles_and_flushes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = PresenceStore(Path(tmp) / "presence.db")
            debouncer = PresenceDebouncer(store, write_interval_seconds=30.0, rssi_delta_threshold=10)
            t0 = datetime(2026, 11, 24, 12, 0, 0, tzinfo=timezone.utc)

            # First observation writes immediately
            self.assertTrue(debouncer.observe("A4:C1:38:9D:BB:76", -60, "H6001", seen_at=t0))
            # Within 30s and small delta -> debounced in memory only
            self.assertFalse(
                debouncer.observe("A4:C1:38:9D:BB:76", -62, "H6001", seen_at=t0 + timedelta(seconds=5))
            )
            live = debouncer.get_live_status("A4:C1:38:9D:BB:76", now=t0 + timedelta(seconds=6))
            self.assertEqual(live["ad_count"], 2)
            self.assertEqual(live["last_rssi"], -62)

            # Flush persists pending count to SQLite
            self.assertEqual(debouncer.flush(), 1)
            persisted = store.get_status("A4:C1:38:9D:BB:76", now=t0 + timedelta(seconds=6))
            self.assertEqual(persisted["ad_count"], 2)

    def test_service_lifecycle_lock_timeout_and_shutdown(self) -> None:
        _FakeScanner.instances = []
        _FakeClient.written = []

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                reg = DeviceRegistry(
                    [DeviceRecord(mac="A4:C1:38:9D:BB:76", name="H6001 Lamp", model="H6001")]
                )
                store = PresenceStore(Path(tmp) / "presence.db")
                svc = GoveeService(
                    registry=reg,
                    store=store,
                    lock_timeout=0.05,
                    write_interval_seconds=30.0,
                    scanner_factory=_FakeScanner,
                    client_factory=_FakeClient,
                )
                await svc.start()
                self.assertEqual(svc.state, RadioState.SCANNING)
                self.assertTrue(_FakeScanner.instances[-1].started)

                # Simulate advertisement callback then debounced flush on shutdown
                svc._on_detection(
                    SimpleNamespace(address="A4:C1:38:9D:BB:76", name="H6001"),
                    SimpleNamespace(rssi=-58, local_name="H6001", manufacturer_data={}),
                )
                svc._on_detection(
                    SimpleNamespace(address="A4:C1:38:9D:BB:76", name="H6001"),
                    SimpleNamespace(rssi=-59, local_name="H6001", manufacturer_data={}),
                )

                # Verify lock timeout when lock is already held
                await svc._radio_lock.acquire()
                try:
                    with self.assertRaises(TimeoutError):
                        await svc.execute_power("H6001 Lamp", True)
                finally:
                    svc._radio_lock.release()

                await svc.shutdown()
                self.assertEqual(svc.state, RadioState.IDLE)
                self.assertTrue(_FakeScanner.instances[-1].stopped)
                persisted = store.get_status("A4:C1:38:9D:BB:76")
                self.assertEqual(persisted["ad_count"], 2)

        asyncio.run(_run())

    def test_fastapi_endpoints_and_scan_only_guard(self) -> None:
        _FakeScanner.instances = []
        _FakeClient.written = []
        with tempfile.TemporaryDirectory() as tmp:
            reg = DeviceRegistry(
                [
                    DeviceRecord(mac="A4:C1:38:9D:BB:76", name="H6001 Lamp", model="H6001"),
                    DeviceRecord(mac="60:74:F4:69:0D:57", name="H6008 Lamp 2", model="H6008"),
                    DeviceRecord(
                        mac="DA:B9:82:46:5E:92",
                        name="Unknown H612F",
                        model="H612F",
                        role="scan_only",
                    ),
                ]
            )
            store = PresenceStore(Path(tmp) / "presence.db")
            svc = GoveeService(
                registry=reg,
                store=store,
                scanner_factory=_FakeScanner,
                client_factory=_FakeClient,
            )
            app = create_app(svc)
            client = TestClient(app)

            dash = client.get("/")
            self.assertEqual(dash.status_code, 200)
            self.assertIn("/static/styles.css", dash.text)
            self.assertIn("/static/app.js", dash.text)
            self.assertIn("section-groups", dash.text)
            self.assertIn("section-lights", dash.text)
            self.assertIn("section-sensors", dash.text)
            self.assertIn("refresh-btn", dash.text)
            self.assertIn("https://github.com/EcstaticTech/govee-watch", dash.text)
            self.assertIn('rel="noopener noreferrer"', dash.text)

            css = client.get("/static/styles.css")
            self.assertEqual(css.status_code, 200)
            self.assertIn("--hue: 230", css.text)
            self.assertIn("--bg-dark: oklch(", css.text)
            self.assertIn("#ffb46b", css.text)
            self.assertIn(".sensor-metrics", css.text)
            self.assertIn(".metric-tile", css.text)
            self.assertIn(".battery-badge", css.text)

            js = client.get("/static/app.js")
            self.assertEqual(js.status_code, 200)
            self.assertNotIn("d.model === 'H6001'", js.text)
            self.assertIn("localStorage", js.text)
            self.assertIn("popover", js.text)
            self.assertIn("/group/${encoded}/color", js.text)
            self.assertIn("patchDeviceCard", js.text)
            self.assertIn("clearSwatchColor", js.text)
            self.assertIn("applySwatchColor", js.text)
            self.assertIn("refresh-btn", js.text)

            self.assertEqual(client.get("/favicon.ico").status_code, 200)
            self.assertEqual(client.get("/site.webmanifest").status_code, 200)
            self.assertEqual(client.get("/static/favicon-32x32.png").status_code, 200)
            self.assertEqual(client.get("/health").json()["status"], "ok")

            devices = client.get("/devices").json()
            self.assertEqual(len(devices), 3)

            power_res = client.post("/power", json={"target": "H6001 Lamp", "on": True})
            self.assertEqual(power_res.status_code, 200)
            self.assertTrue(power_res.json()["ok"])

            color_res = client.post(
                "/color",
                json={"target": "H6001 Lamp", "color": "FF8000", "brightness": 75},
            )
            self.assertEqual(color_res.status_code, 200)

            h6008_color = client.post(
                "/color",
                json={"target": "H6008 Lamp 2", "color": "00FF88", "brightness": 50},
            )
            self.assertEqual(h6008_color.status_code, 200)

            white_res = client.post(
                "/white/H6001%20Lamp",
                json={"temperature": "warm", "brightness": 80},
            )
            self.assertEqual(white_res.status_code, 200)
            self.assertIn("2700K", white_res.json()["detail"])

            bad_white = client.post("/white/H6001%20Lamp", json={"temperature": 2000})
            self.assertEqual(bad_white.status_code, 400)

            blocked = client.post("/power", json={"target": "Unknown H612F", "on": True})
            self.assertEqual(blocked.status_code, 400)

    def test_group_partial_failure_attempts_all_devices(self) -> None:
        _FakeScanner.instances = []

        class _PartialFailClient:
            calls: list[str] = []

            def __init__(self, address: str, timeout: float = 10.0) -> None:
                self.address = address
                self.is_connected = True

            async def __aenter__(self):
                type(self).calls.append(self.address)
                if self.address == "60:74:F4:66:05:4B":
                    raise TimeoutError("bulb unplugged")
                return self

            async def __aexit__(self, exc_type, exc, tb) -> None:
                return None

            async def write_gatt_char(self, char_uuid: str, packet: bytes, response: bool = False) -> None:
                return None

        with tempfile.TemporaryDirectory() as tmp:
            reg = DeviceRegistry(
                devices=[
                    DeviceRecord(mac="60:74:F4:6D:16:13", name="Ceiling 1", model="H6008"),
                    DeviceRecord(mac="60:74:F4:66:05:4B", name="Ceiling 2", model="H6008"),
                    DeviceRecord(mac="60:74:F4:69:08:9B", name="Ceiling 3", model="H6008"),
                ],
                groups=[],
            )
            from govee_watch.registry import GroupRecord

            reg = DeviceRegistry(
                devices=reg.devices,
                groups=[
                    GroupRecord(
                        name="Ceiling Lights",
                        macs=("60:74:F4:6D:16:13", "60:74:F4:66:05:4B", "60:74:F4:69:08:9B"),
                    )
                ],
            )
            store = PresenceStore(Path(tmp) / "presence.db")
            svc = GoveeService(
                registry=reg,
                store=store,
                retries=2,
                backoff=0.0,
                scanner_factory=_FakeScanner,
                client_factory=_PartialFailClient,
            )
            client = TestClient(create_app(svc))

            groups = client.get("/groups").json()
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0]["name"], "Ceiling Lights")

            res = client.post("/group/Ceiling%20Lights/power", json={"on": False})
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertFalse(body["ok"])
            self.assertEqual(len(body["results"]), 3)
            self.assertTrue(body["results"][0]["ok"])
            self.assertFalse(body["results"][1]["ok"])
            self.assertEqual(body["results"][1]["attempts"], 2)
            self.assertIn("unplugged", body["results"][1]["error"])
            self.assertTrue(body["results"][2]["ok"])

            white_grp = client.post("/group/Ceiling%20Lights/white", json={"temperature": "cool"})
            self.assertEqual(white_grp.status_code, 200)
            white_body = white_grp.json()
            self.assertFalse(white_body["ok"])
            self.assertEqual(len(white_body["results"]), 3)
            self.assertTrue(white_body["results"][0]["ok"])
            self.assertFalse(white_body["results"][1]["ok"])
            self.assertTrue(white_body["results"][2]["ok"])

    def test_periodic_retention_timer_prunes_while_running(self) -> None:
        _FakeScanner.instances = []

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = PresenceStore(Path(tmp) / "presence.db")
                svc = GoveeService(
                    registry=DeviceRegistry([]),
                    store=store,
                    retention_interval_seconds=0.05,
                    scanner_factory=_FakeScanner,
                    client_factory=_FakeClient,
                )
                await svc.start()
                # Insert an old sample *after* startup pruning to prove the timer prunes it
                old_ts = datetime.now(timezone.utc) - timedelta(days=45)
                store.record_seen("A4:C1:38:9D:BB:76", -60, seen_at=old_ts)
                await asyncio.sleep(0.15)
                await svc.shutdown()

                with store._connect() as conn:
                    count = conn.execute("SELECT COUNT(*) FROM rssi_samples").fetchone()[0]
                self.assertEqual(count, 0)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
