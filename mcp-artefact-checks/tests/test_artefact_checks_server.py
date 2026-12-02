"""The server's tools on a mocked network, its HTTP application in process, and its commands."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from jsonschema import Draft202012Validator

from dd_artefact_fetch import Client
from dd_mcp_artefact_checks import Tools, create_app
from dd_mcp_artefact_checks.cli import hosts, max_bytes, parser
from dd_mcp_artefact_checks.tools import DEFAULT_MAX_BYTES

ZENODO = "https://zenodo.org/api/records/123"
README = b"# Data\n"
SCRIPT = b"open('/home/someone/data.csv')\n"
TABLE = b"site,depth\nA,1.5\nB,2.0\n"


def md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def zenodo(status: int | None = None) -> Client:
    files = {"README.md": README, "run.py": SCRIPT, "depths.csv": TABLE}
    record = {
        "files": [
            {
                "key": name,
                "size": len(data),
                "checksum": f"md5:{md5(data)}",
                "links": {"self": f"{ZENODO}/files/{name}/content"},
            }
            for name, data in files.items()
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if status is not None:
            return httpx.Response(status)
        if url == ZENODO:
            return httpx.Response(200, json=record)
        for name, data in files.items():
            if url == f"{ZENODO}/files/{name}/content":
                return httpx.Response(200, content=data)
        return httpx.Response(404)

    return Client(transport=httpx.MockTransport(handler), waits=(), sleep=lambda _: None)


def answered(tools: Tools, tool: str, **arguments: str) -> list[dict[str, Any]]:
    """The records a call answered, checked against the tool's output schema."""
    result = tools.call(tool, arguments)
    assert not result.is_error, result.content
    schema = next(t.output_schema for t in tools.listed if t.name == tool)
    assert schema is not None and result.structured_content is not None
    Draft202012Validator(schema).validate(result.structured_content)
    records: list[dict[str, Any]] = result.structured_content["records"]
    return records


def no_integers(value: Any) -> bool:
    if isinstance(value, dict):
        return all(no_integers(v) for v in value.values())
    if isinstance(value, list):
        return all(no_integers(v) for v in value)
    return isinstance(value, bool) or not isinstance(value, int)


def test_every_tool_declares_valid_schemas() -> None:
    for tool in Tools(local=True, client=zenodo()).listed:
        Draft202012Validator.check_schema(tool.input_schema)
        assert tool.output_schema is not None
        Draft202012Validator.check_schema(tool.output_schema)


def test_a_published_artefact_is_fetched_checked_and_deleted() -> None:
    before = set(Path(tempfile.gettempdir()).glob("artefact-checks-*"))
    [record] = answered(
        Tools(client=zenodo()), "check_published_artefact", identifier="10.5281/zenodo.123"
    )
    assert (record["source"], record["fetch_outcome"]) == ("zenodo:123", "fetched")
    checks = {c["check"]: c for c in record["checks"]}
    assert checks["readme"]["status"] == "met"
    assert checks["relative_paths"]["status"] == "not_met"
    assert checks["relative_paths"]["evidence"] == [{"path": "run.py", "line": "1"}]
    assert no_integers(record)
    assert set(Path(tempfile.gettempdir()).glob("artefact-checks-*")) == before


def test_a_published_artefact_s_data_files_are_checked_and_their_formats_listed() -> None:
    [record] = answered(
        Tools(client=zenodo()), "check_published_artefact", identifier="10.5281/zenodo.123"
    )
    checks = {c["check"]: c for c in record["checks"]}
    for name in ("data_dictionary", "tables_well_formed", "units", "file_formats"):
        assert name in checks, name
    assert checks["units"]["status"] == "not_met"
    formats = {f["path"]: f for f in record["formats"]}
    assert formats["depths.csv"]["puid"] == "x-fmt/18"
    assert formats["depths.csv"]["open"] is True
    assert "run.py" not in formats
    assert record["files"]["tables"] == "1"


def test_an_identifier_no_rule_reads_has_no_records() -> None:
    assert (
        answered(Tools(client=zenodo()), "check_published_artefact", identifier="10.1000/x") == []
    )


def test_a_record_the_host_lacks_is_a_record_saying_so() -> None:
    tools = Tools(client=zenodo(status=404))
    [record] = answered(tools, "check_published_artefact", identifier="10.5281/zenodo.123")
    assert record["fetch_outcome"] == "not_found" and record["checks"] == []


def test_a_host_that_cannot_be_asked_is_an_error() -> None:
    result = Tools(client=zenodo(status=503)).call(
        "check_published_artefact", {"identifier": "10.5281/zenodo.123"}
    )
    assert result.is_error


def test_check_folder_is_neither_listed_nor_answered_unless_local(tmp_path: Path) -> None:
    tools = Tools(client=zenodo())
    assert [t.name for t in tools.listed] == ["check_published_artefact"]
    assert tools.call("check_folder", {"path": str(tmp_path)}).is_error


def test_a_local_folder_is_checked_by_its_absolute_path(tmp_path: Path) -> None:
    folder = tmp_path / "analysis"
    folder.mkdir()
    (folder / "README.md").write_text("# Analysis\n")
    tools = Tools(local=True, client=zenodo())
    [record] = answered(tools, "check_folder", path=str(folder))
    assert record["folder"] == "analysis"
    assert str(tmp_path) not in str(record)  # the report names files, never where they are


@pytest.mark.parametrize("path", ["relative/folder", "/no/such/folder"])
def test_check_folder_refuses_a_path_that_is_not_an_absolute_folder(path: str) -> None:
    assert Tools(local=True, client=zenodo()).call("check_folder", {"path": path}).is_error


@pytest.mark.parametrize("arguments", [{}, {"identifier": ""}, {"id": "10.5281/zenodo.1"}])
def test_a_missing_argument_is_an_error(arguments: dict[str, str]) -> None:
    assert Tools(client=zenodo()).call("check_published_artefact", arguments).is_error


def test_the_http_server_never_offers_check_folder() -> None:
    with pytest.raises(ValueError, match="stdio"):
        create_app(Tools(local=True, client=zenodo()))


def mcp_post(body: dict[str, Any], host: str = "127.0.0.1") -> httpx.Response:
    """`body` posted to the server's MCP path through the application, in process."""
    app = create_app(Tools(client=zenodo()))

    async def post() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with (
            app.manager.run(),
            httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as http,
        ):
            return await http.post(
                "/artefact-checks/mcp",
                json=body,
                headers={
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": "2025-06-18",
                },
            )

    return anyio.run(post)


def test_the_http_server_lists_one_tool() -> None:
    resp = mcp_post({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert resp.status_code == 200, resp.text
    assert [t["name"] for t in resp.json()["result"]["tools"]] == ["check_published_artefact"]


def test_the_http_server_refuses_a_host_it_was_not_told_of() -> None:
    resp = mcp_post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, host="evil.example")
    assert resp.status_code in (400, 403, 421)


def asgi_get(path: str) -> httpx.Response:
    app = create_app(Tools(client=zenodo()))

    async def get() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            return await http.get(path)

    return anyio.run(get)


def test_health_names_the_server_and_its_tools() -> None:
    health = asgi_get("/healthz").json()
    assert health["server"] == "artefact-checks"
    assert health["tools"] == ["check_published_artefact"]


def test_any_other_path_is_not_found() -> None:
    assert asgi_get("/other").status_code == 404


def test_local_is_an_option_of_stdio_only() -> None:
    assert parser().parse_args(["stdio", "--local"]).local
    with pytest.raises(SystemExit):
        parser().parse_args(["serve", "--local"])


def test_settings_from_the_environment() -> None:
    assert hosts({"DD_ARTEFACT_CHECKS_HOSTS": " checks , other "})[-2:] == ["checks", "other"]
    assert max_bytes({}, None) == DEFAULT_MAX_BYTES
    assert max_bytes({"DD_ARTEFACT_CHECKS_MAX_BYTES": "1000"}, None) == 1000
    assert max_bytes({"DD_ARTEFACT_CHECKS_MAX_BYTES": "1000"}, 5) == 5
