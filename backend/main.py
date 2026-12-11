import asyncio
import os
import re
import secrets
import threading
import time
from contextlib import asynccontextmanager, suppress
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .assistant import Intent, build_assistant
from .benchmark import run_benchmark
from .booking import BookingEngine, BookingError, HOLD_SECONDS
from .catalog import STATIONS, today
from .smart_booking import SmartPlan, preview_plan, run_plan

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
BOOT_LOCK = threading.Lock()
COOKIE = "berthwise_session"


def validate_day(value):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Enter a travel date in YYYY-MM-DD format.") from None
    if day < today() or day > today() + timedelta(days=30):
        raise ValueError("Choose a date between today and 30 days from today.")
    return str(day)


class ReserveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    train: Annotated[str, StringConstraints(pattern=r"^\d{5}$")]
    day: date
    coach: Literal["SL", "3AC", "CC"]
    passengers: Annotated[int, Field(ge=1, le=4)]
    preference: Literal["Lower", "Middle", "Upper", "Side lower", "Window", "Aisle"] | None = None
    waitlist: bool = False
    accept_alternatives: bool = False
    replaces: Annotated[str, StringConstraints(pattern=r"^BW[A-Fa-f0-9]{12}$")] | None = None


class ChatRequest(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]
    context: Intent = Field(default_factory=Intent)


def create_app(path=None):
    store = path or os.getenv("BERTHWISE_DB", str(ROOT / "data" / "berthwise.db"))

    @asynccontextmanager
    async def lifespan(app):
        def setup():
            with BOOT_LOCK:
                engine = BookingEngine(store)
                engine.seed(str(today()))
                return engine

        engine = await asyncio.to_thread(setup)
        app.state.engine = engine
        app.state.assistant = build_assistant(engine, validate_day)
        app.state.benchmark_lock = threading.Lock()
        app.state.chat_lock = threading.Lock()
        app.state.chat_windows = {}

        async def expire():
            while True:
                await asyncio.to_thread(engine.recover)
                await asyncio.sleep(2)

        worker = asyncio.create_task(expire())
        try:
            yield
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    app = FastAPI(title="Berthwise Railway Simulator", lifespan=lifespan)

    @app.exception_handler(BookingError)
    async def booking_error(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.middleware("http")
    async def check_origin(request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            host = request.headers.get("x-forwarded-host") or request.headers.get("host")
            if origin and origin.split("://", 1)[-1] != host and origin not in {
                "http://localhost:5173", "http://127.0.0.1:5173"
            }:
                return JSONResponse({"detail": "Invalid request origin."}, status_code=403)
        return await call_next(request)

    def owner(request):
        value = request.cookies.get(COOKIE, "")
        if not TOKEN.fullmatch(value):
            raise HTTPException(401, "Start a browser session first.")
        return value

    @app.get("/api/session")
    def session(request: Request, response: Response):
        if not TOKEN.fullmatch(request.cookies.get(COOKIE, "")):
            response.set_cookie(COOKIE, secrets.token_urlsafe(32), httponly=True, samesite="lax",
                                secure=request.url.scheme == "https", max_age=30 * 86400)
        response.headers["Cache-Control"] = "no-store"
        return {"day": str(today()), "max_day": str(today() + timedelta(days=30)), "stations": STATIONS,
                "hold_seconds": HOLD_SECONDS, "model_configured": bool(os.getenv("GEMINI_API_KEY"))}

    @app.get("/api/search")
    def search(request: Request, day: str, origin: str | None = None, destination: str | None = None,
               passengers: Annotated[int, Query(ge=1, le=4)] = 1,
               preference: Literal["Lower", "Middle", "Upper", "Side lower", "Window", "Aisle"] | None = None):
        try:
            travel_day = validate_day(day)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if ((origin and origin not in STATIONS) or (destination and destination not in STATIONS)
                or (origin and origin == destination)):
            raise HTTPException(422, "Choose two different supported stations.")
        return request.app.state.engine.search(travel_day, origin, destination, passengers, preference)

    @app.get("/api/tickets")
    def tickets(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return request.app.state.engine.tickets(owner(request))

    @app.post("/api/reservations")
    def reserve(request: Request, selection: ReserveRequest,
                idempotency_key: Annotated[str, Header(min_length=8, max_length=128)]):
        try:
            day = validate_day(str(selection.day))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return request.app.state.engine.reserve(owner(request), idempotency_key,
                                                **(selection.model_dump() | {"day": day}))

    @app.post("/api/smart-booking/preview")
    def smart_preview(request: Request, plan: SmartPlan):
        owner(request)
        try:
            validate_day(str(plan.day))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return preview_plan(request.app.state.engine, plan)

    @app.post("/api/smart-booking")
    def smart_book(request: Request, plan: SmartPlan,
                   idempotency_key: Annotated[str, Header(min_length=8, max_length=128)]):
        return run_plan(request.app.state.engine, owner(request), idempotency_key, plan, validate_day)

    @app.post("/api/tickets/{pnr}/confirm")
    def confirm(request: Request, pnr: str):
        return request.app.state.engine.confirm(owner(request), pnr)

    @app.post("/api/tickets/{pnr}/cancel")
    def cancel(request: Request, pnr: str):
        return request.app.state.engine.cancel(owner(request), pnr)

    @app.post("/api/assistant")
    def assistant(request: Request, chat: ChatRequest):
        identity = owner(request)
        now = time.monotonic()
        # Bound model use across anonymous sessions from the same network address.
        address = request.client.host if request.client else identity
        with request.app.state.chat_lock:
            windows = request.app.state.chat_windows
            for address_key, timestamps in tuple(windows.items()):
                if timestamps[-1] <= now - 60:
                    del windows[address_key]
            recent = [timestamp for timestamp in windows.get(address, []) if timestamp > now - 60]
            if len(recent) >= 20:
                raise HTTPException(429, "Too many assistant requests. Try again in a minute.")
            windows[address] = recent + [now]
        state = request.app.state.assistant.invoke(
            {"text": chat.text, "context": chat.context.model_dump(exclude_none=True), "owner": identity}
        )
        return state["result"] | {"routing": state["route"], "masked": state["masked"],
                                  "model_usage": state["model_usage"]}

    @app.post("/api/benchmark")
    def benchmark(request: Request):
        owner(request)
        lock = request.app.state.benchmark_lock
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "A benchmark is already running.")
        try:
            return run_benchmark()
        finally:
            lock.release()

    dist = ROOT / "web" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/")
        def frontend():
            return FileResponse(dist / "index.html")

        @app.get("/rail-hero.webp")
        def hero():
            return FileResponse(dist / "rail-hero.webp")

    return app


app = create_app()
