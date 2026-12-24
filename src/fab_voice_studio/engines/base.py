"""What every speech engine must offer, and the helpers they share."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any, Protocol

import httpx

from ..domain.models import (
    Cancelled,
    CancelToken,
    Capabilities,
    EngineRejected,
    EngineStatus,
    EngineUnavailable,
    Model,
    SpeechRequest,
    SpeechResult,
    TryAgain,
    Voice,
)


class SpeechEngine(Protocol):
    key: str
    name: str

    def status(self) -> EngineStatus: ...
    def models(self) -> list[Model]: ...
    def capabilities(self, model: str | None) -> Capabilities: ...
    def voices(self) -> list[Voice]: ...
    def synthesize(self, request: SpeechRequest, cancel: CancelToken) -> SpeechResult: ...


class NetworkGate:
    """Every network call passes here first, so Offline mode can promise silence."""

    def __init__(self, is_open: Callable[[], bool] = lambda: True) -> None:
        self.is_open = is_open

    def check(self) -> None:
        if not self.is_open():
            raise EngineUnavailable("Offline mode is on, so online engines are not contacted.")


def run_cancellable[T](work: Coroutine[Any, Any, T], cancel: CancelToken, timeout: float = 120) -> T:
    """Run async work on this worker thread and drop it within a tenth of a second when Stop is pressed."""

    async def watch() -> T:
        task = asyncio.ensure_future(work)
        waited = 0.0
        while not task.done():
            await asyncio.wait({task}, timeout=0.1)
            waited += 0.1
            if cancel.cancelled or (waited > timeout and not task.done()):
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                if cancel.cancelled:
                    raise Cancelled()
                raise TryAgain("The engine took too long to answer.")
        return task.result()

    return asyncio.run(watch())


def http_problem(name: str, status: int, message: str = "") -> EngineUnavailable | EngineRejected:
    detail = f" It said: {message}" if message else ""
    if status == 429 or status >= 500:
        return TryAgain(f"{name} is busy ({status}).{detail}")
    if status == 401:
        return EngineRejected(f"{name} did not accept the key. Check it in Settings.{detail}")
    if status == 402:
        return EngineRejected(f"Your {name} account is out of credits.{detail}")
    if status == 403:
        return EngineRejected(f"Your {name} plan or key does not allow this.{detail}")
    return EngineRejected(f"{name} refused the request ({status}).{detail}")


def network_problem(name: str, error: Exception) -> TryAgain:
    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return TryAgain(f"{name} took too long to answer.")
    return TryAgain(f"{name} can’t be reached. Check the internet connection.")
