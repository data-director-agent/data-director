"""The server as the Data Director's tool gateway reaches it: over HTTP, listed and pinned, with
each description found recorded by `fdd_id` and hashed whole under `dd-json-document-v1`."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
import uvicorn
from fdd_server_samples import snapshot

from dd_harness.gateway.config import ToolServer, tools_digest
from dd_harness.gateway.core import Gateway, recorded
from dd_harness.gateway.upstream import Upstream
from dd_mcp_fdd.app import create_app
from dd_mcp_fdd.tools import Tools
from dd_sdk.evidence import DOCUMENT_CANONICALISATION, content_hash


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(Tools(snapshot())), host="127.0.0.1", port=port, log_level="warning"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the server did not start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def gateway(base_url: str) -> Gateway:
    listed = Tools(snapshot()).listed
    tools = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in listed]
    connected = Gateway(
        [
            ToolServer(
                name="fdd",
                url=f"{base_url}/fdd/mcp",
                id_field="fdd_id",
                canonicalisation=DOCUMENT_CANONICALISATION,
                tools_sha256=tools_digest(tools),
                snapshot_ref=snapshot().release.snapshot_ref,
            )
        ],
        Upstream(),
    )
    connected.connect()
    return connected


def test_the_gateway_lists_and_pins_the_server_over_http(gateway: Gateway) -> None:
    assert gateway.unavailable == {}
    assert set(gateway.available) == {"fdd"}


def test_health_names_the_snapshot_served(base_url: str) -> None:
    body = httpx.get(f"{base_url}/healthz").json()
    assert body["status"] == "ok" and body["snapshot_ref"] == snapshot().release.snapshot_ref


def test_the_server_refuses_a_host_it_was_not_told_of(base_url: str) -> None:
    resp = httpx.post(
        f"{base_url}/fdd/mcp",
        headers={"Host": "attacker.example", "Content-Type": "application/json"},
        content=b"{}",
    )
    assert resp.status_code in {400, 421}


def test_each_description_found_is_recorded_and_hashed_by_the_gateway(gateway: Gateway) -> None:
    pinned = gateway.available["fdd"]
    result = asyncio.run(
        gateway.upstream.call_tool(pinned.server, "find_format_descriptions", {"extension": "csv"})
    )
    assert not result.is_error and result.structured_content is not None
    found = result.structured_content["records"]
    assert {r["fdd_id"] for r in found} == {"fdd000001", "fdd000002"}
    retrievals = recorded(
        pinned, "find_format_descriptions", result.structured_content, datetime.now(UTC)
    )
    assert [r.source_id for r in retrievals] == [f"tool:fdd/{r['fdd_id']}" for r in found]
    assert [r.content_hash for r in retrievals] == [
        content_hash(r, DOCUMENT_CANONICALISATION) for r in found
    ]


def test_a_miss_records_nothing(gateway: Gateway) -> None:
    pinned = gateway.available["fdd"]
    result = asyncio.run(
        gateway.upstream.call_tool(pinned.server, "get_format_description", {"id": "fdd999999"})
    )
    assert not result.is_error and result.structured_content == {"records": []}
    assert recorded(pinned, "get_format_description", {"records": []}, datetime.now(UTC)) == []


def test_any_other_path_is_not_found(base_url: str) -> None:
    assert httpx.get(f"{base_url}/spdx/mcp").status_code == 404
