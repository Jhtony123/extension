"""ComfyUI Binding client: Job vs Authoring HTTP buckets (no process spawn)."""
from __future__ import annotations

import socket
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from comfy_policy import egress_allows

AUTHORING_TIMEOUT: tuple[float, float] = (10.0, 30.0)
JOB_TIMEOUT: tuple[float, float] = (10.0, 120.0)
JOB_UPLOAD_TIMEOUT: tuple[float, float] = (10.0, 60.0)
JOB_PROMPT_TIMEOUT: tuple[float, float] = (10.0, 30.0)
CIRCUIT_THRESHOLD = 3
CIRCUIT_COOLDOWN_SEC = 30.0


class ComfyUrlForbidden(Exception):
    """base_url failed Egress PEP (not rewritten to loopback)."""


class ComfyUnreachable(Exception):
    """DNS / TCP / refused / connect timeout talking to Comfy."""


def is_connect_failure(exc: BaseException) -> bool:
    """True only for DNS / TCP / refused / connect timeout. HTTP 5xx is False."""
    if isinstance(exc, httpx.HTTPStatusError):
        return False
    if isinstance(exc, httpx.ConnectTimeout):
        return True
    if isinstance(exc, httpx.ConnectError):
        return True
    if isinstance(exc, ConnectionRefusedError):
        return True
    if isinstance(exc, socket.gaierror):
        return True
    return False


class Circuit:
    """In-process Job-bucket breaker. Authoring success must not Close."""

    def __init__(
        self,
        *,
        threshold: int = CIRCUIT_THRESHOLD,
        cooldown_sec: float = CIRCUIT_COOLDOWN_SEC,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._threshold = threshold
        self._cooldown_sec = cooldown_sec
        self._clock: Callable[[], float] = time.monotonic if clock is None else clock
        self._failures = 0
        self._opened_at: float | None = None
        self._state = "closed"

    def _refresh_half_open(self) -> None:
        if self._state != "open" or self._opened_at is None:
            return
        if self._clock() - self._opened_at >= self._cooldown_sec:
            self._state = "half-open"

    @property
    def state(self) -> str:
        self._refresh_half_open()
        return self._state

    def record_job_unreachable(self) -> None:
        self._failures += 1
        if self._failures >= self._threshold:
            self._state = "open"
            self._opened_at = self._clock()

    def record_job_success(self) -> None:
        self._failures = 0
        self._opened_at = None
        self._state = "closed"

    def allow_submit(self) -> bool:
        self._refresh_half_open()
        return self._state in {"closed", "half-open"}


def _raise_for_status(resp: Any) -> None:
    raise_fn = getattr(resp, "raise_for_status", None)
    if callable(raise_fn):
        raise_fn()
        return
    status = getattr(resp, "status_code", None)
    if isinstance(status, int) and status >= 400:
        request = getattr(resp, "request", None)
        if request is None:
            request = httpx.Request("GET", "http://127.0.0.1/")
        if isinstance(resp, httpx.Response):
            raise httpx.HTTPStatusError(f"HTTP {status}", request=request, response=resp)
        raise httpx.HTTPStatusError(
            f"HTTP {status}",
            request=request,
            response=httpx.Response(status, request=request),
        )


def _response_json(resp: Any) -> Any:
    json_fn = getattr(resp, "json", None)
    if callable(json_fn):
        return json_fn()
    return resp


def _as_httpx_timeout(pair: tuple[float, float]) -> httpx.Timeout:
    connect, read = pair
    return httpx.Timeout(connect=connect, read=read, write=read, pool=connect)


def _response_bytes(resp: Any) -> bytes:
    content = getattr(resp, "content", None)
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    if isinstance(content, str):
        return content.encode("utf-8")
    return b""


class ComfyUIClient:
    def __init__(
        self,
        base_url: str,
        *,
        http: Any | None = None,
        spawn_forbidden: bool = True,
    ) -> None:
        if not egress_allows(base_url):
            raise ComfyUrlForbidden(f"comfy base_url forbidden: {base_url}")
        self.base_url = str(base_url).rstrip("/")
        self._http = http
        self._owned_client: Any | None = None
        self.spawn_forbidden = spawn_forbidden
        self.poll_failures = 0
        self.circuit = Circuit()

    def object_info(self, timeout: tuple[float, float] = (10, 30)) -> Any:
        return self._authoring_request("GET", "/object_info", timeout=timeout)

    def models(self, folder: str) -> Any:
        name = str(folder or "").strip()
        return self._authoring_request("GET", f"/models/{name}", timeout=AUTHORING_TIMEOUT)

    def upload_image(
        self,
        path: str | Path,
        *,
        filename: str | None = None,
        payload: bytes | None = None,
    ) -> Any:
        file_path = Path(path)
        name = filename if filename else file_path.name
        data = payload if payload is not None else file_path.read_bytes()
        files = {"image": (name, data, "application/octet-stream")}
        return self._job_request(
            "POST",
            "/upload/image",
            timeout=JOB_UPLOAD_TIMEOUT,
            files=files,
        )

    def prompt(self, workflow: dict[str, Any], *, client_id: str = "") -> Any:
        body: dict[str, Any] = {"prompt": workflow}
        if client_id:
            body["client_id"] = client_id
        return self._job_request("POST", "/prompt", timeout=JOB_PROMPT_TIMEOUT, json=body)

    def history(self, prompt_id: str) -> Any:
        return self._job_request("GET", f"/history/{prompt_id}", timeout=JOB_TIMEOUT)

    def queue(self) -> Any:
        return self._job_request("GET", "/queue", timeout=JOB_TIMEOUT)

    def view(self, filename: str, *, folder_type: str = "output", subfolder: str = "") -> bytes:
        params = {"filename": filename, "type": folder_type, "subfolder": subfolder}
        raw = self._job_request("GET", "/view", timeout=JOB_TIMEOUT, params=params, as_bytes=True)
        return raw if isinstance(raw, bytes) else _response_bytes(raw)

    def interrupt(self, prompt_id: str = "") -> Any:
        """Stop a running prompt. Empty id = Comfy global interrupt (unsafe if another look is running)."""
        pid = str(prompt_id or "").strip()
        body = {"prompt_id": pid} if pid else {}
        return self._job_request("POST", "/interrupt", timeout=JOB_TIMEOUT, json=body)

    def free(self, *, unload_models: bool = False, free_memory: bool = False) -> Any:
        """POST /free. free_memory also unloads models (Comfy prompt_worker)."""
        return self._job_request(
            "POST",
            "/free",
            timeout=JOB_TIMEOUT,
            json={"unload_models": bool(unload_models), "free_memory": bool(free_memory)},
        )

    def history_delete(self, prompt_id: str) -> Any:
        pid = str(prompt_id or "").strip()
        if not pid:
            return {}
        return self._job_request(
            "POST",
            "/history",
            timeout=JOB_TIMEOUT,
            json={"delete": [pid]},
        )

    def queue_delete(self, prompt_id: str) -> Any:
        return self._job_request(
            "POST",
            "/queue",
            timeout=JOB_TIMEOUT,
            json={"delete": [prompt_id]},
        )

    def _authoring_request(
        self,
        method: str,
        path: str,
        *,
        timeout: tuple[float, float],
        **kwargs: Any,
    ) -> Any:
        try:
            resp = self._send(method, path, timeout=timeout, **kwargs)
            _raise_for_status(resp)
        except Exception as exc:
            if is_connect_failure(exc):
                raise ComfyUnreachable(str(exc)) from exc
            raise
        return _response_json(resp)

    def _job_request(
        self,
        method: str,
        path: str,
        *,
        timeout: tuple[float, float],
        as_bytes: bool = False,
        **kwargs: Any,
    ) -> Any:
        try:
            resp = self._send(method, path, timeout=timeout, **kwargs)
            _raise_for_status(resp)
        except Exception as exc:
            if is_connect_failure(exc):
                self.poll_failures += 1
                self.circuit.record_job_unreachable()
                raise ComfyUnreachable(str(exc)) from exc
            raise
        self.poll_failures = 0
        self.circuit.record_job_success()
        if as_bytes:
            return _response_bytes(resp)
        return _response_json(resp)

    def _send(self, method: str, path: str, *, timeout: tuple[float, float], **kwargs: Any) -> Any:
        url = f"{self.base_url}{path}"
        verb = method.lower()
        hx_timeout = _as_httpx_timeout(timeout)
        injected = self._http
        if injected is not None:
            fn = getattr(injected, verb)
            return fn(url, timeout=hx_timeout, **kwargs)
        if self._owned_client is None:
            self._owned_client = httpx.Client(follow_redirects=False)
        fn = getattr(self._owned_client, verb)
        return fn(url, timeout=hx_timeout, **kwargs)
