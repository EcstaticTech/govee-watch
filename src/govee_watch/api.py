from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from govee_watch import __version__
from govee_watch.service import GoveeService

STATIC_DIR = Path(__file__).resolve().parent / "static"


class DeviceStatusResponse(BaseModel):
    name: str
    mac: str
    model: str
    role: str
    location: str
    controllable: bool
    last_seen: str | None
    last_rssi: int | None
    avg_rssi: float | None
    ad_count: int
    is_present: bool
    power_state: bool | None


class GroupInfoResponse(BaseModel):
    name: str
    label: str
    macs: list[str]


class PowerRequest(BaseModel):
    target: str = Field(..., min_length=1)
    on: bool


class GroupPowerRequest(BaseModel):
    on: bool


class ColorRequest(BaseModel):
    target: str = Field(..., min_length=1)
    color: str = Field(..., min_length=6, max_length=7)
    brightness: int | None = Field(default=None, ge=0, le=100)


class GroupColorRequest(BaseModel):
    color: str = Field(..., min_length=6, max_length=7)
    brightness: int | None = Field(default=None, ge=0, le=100)


class WhiteRequest(BaseModel):
    temperature: str | int
    brightness: int | None = Field(default=None, ge=0, le=100)


class CommandResponse(BaseModel):
    ok: bool
    mac: str
    name: str
    detail: str


class GroupDeviceResult(BaseModel):
    mac: str
    name: str
    ok: bool
    error: str | None
    attempts: int


class GroupCommandResponse(BaseModel):
    group: str
    ok: bool
    results: list[GroupDeviceResult]


def create_app(service: GoveeService) -> FastAPI:
    """Create the localhost FastAPI application backed by GoveeService."""
    app = FastAPI(title="govee-watch", version=__version__)
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.ico")

    @app.get("/site.webmanifest", include_in_schema=False)
    async def webmanifest() -> FileResponse:
        return FileResponse(STATIC_DIR / "site.webmanifest", media_type="application/manifest+json")

    @app.get("/", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "radio_state": service.state.value}

    @app.get("/groups", response_model=list[GroupInfoResponse])
    async def list_groups() -> list[dict]:
        return service.list_groups()

    @app.get("/devices", response_model=list[DeviceStatusResponse])
    async def list_devices() -> list[dict]:
        return service.list_device_statuses()

    @app.get("/devices/{mac}", response_model=DeviceStatusResponse)
    async def get_device(mac: str) -> dict:
        item = service.get_device_status(mac)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Device '{mac}' not found")
        return item

    @app.post("/power", response_model=CommandResponse)
    async def post_power(req: PowerRequest) -> CommandResponse:
        try:
            mac, name = await service.execute_power(req.target, req.on)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        state = "ON" if req.on else "OFF"
        return CommandResponse(ok=True, mac=mac, name=name, detail=f"Sent {state} to {name} ({mac})")

    @app.post("/color", response_model=CommandResponse)
    async def post_color(req: ColorRequest) -> CommandResponse:
        try:
            mac, name = await service.execute_color(req.target, req.color, req.brightness)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        return CommandResponse(
            ok=True,
            mac=mac,
            name=name,
            detail=f"Sent color {req.color.upper()} to {name} ({mac})",
        )

    @app.post("/group/{name}/power", response_model=GroupCommandResponse)
    async def post_group_power(name: str, req: GroupPowerRequest) -> dict:
        try:
            return await service.execute_group_power(name, req.on)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/group/{name}/color", response_model=GroupCommandResponse)
    async def post_group_color(name: str, req: GroupColorRequest) -> dict:
        try:
            return await service.execute_group_color(name, req.color, req.brightness)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/white/{name}", response_model=CommandResponse)
    async def post_white(name: str, req: WhiteRequest) -> CommandResponse:
        try:
            mac, dev_name, kelvin = await service.execute_white(name, req.temperature, req.brightness)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        return CommandResponse(
            ok=True,
            mac=mac,
            name=dev_name,
            detail=f"Sent white {kelvin}K to {dev_name} ({mac})",
        )

    @app.post("/group/{name}/white", response_model=GroupCommandResponse)
    async def post_group_white(name: str, req: WhiteRequest) -> dict:
        try:
            return await service.execute_group_white(name, req.temperature, req.brightness)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app
