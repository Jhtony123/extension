"""Execution Lease: in-process single-flight on (canvas_id, canvas_node_id)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class AdmitOk:
    ok: bool = True
    job_token: str = ""


@dataclass(frozen=True)
class AdmitRejected:
    ok: bool = False
    error_code: str = "single_flight"


def lease_key(canvas_id: object, canvas_node_id: object) -> tuple[str, str]:
    return (str(canvas_id or "").strip(), str(canvas_node_id or "").strip())


def admit(
    inflight: dict[tuple[str, str], str],
    canvas_id: object,
    canvas_node_id: object,
) -> AdmitOk | AdmitRejected:
    key = lease_key(canvas_id, canvas_node_id)
    if not key[0] or not key[1]:
        return AdmitRejected()
    if key in inflight:
        return AdmitRejected()
    token = uuid.uuid4().hex
    inflight[key] = token
    return AdmitOk(job_token=token)


def release(
    inflight: dict[tuple[str, str], str],
    canvas_id: object,
    canvas_node_id: object,
    token: str | None = None,
) -> None:
    key = lease_key(canvas_id, canvas_node_id)
    current = inflight.get(key)
    if current is None:
        return
    if token is not None and current != token:
        return
    del inflight[key]
