"""`dd.py keys` (scripts/ddtool/keys.py): which keys it finds, the request it sends for each, and
what it makes of the answer. No request leaves the test: a stand-in answers."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from ddtool import keys, paths  # noqa: E402
from ddtool.common import DevError  # noqa: E402
from ddtool.vm import Done, System, Vm  # noqa: E402

KEY = "sk-ant-test-0123456789abcd"
OTHER = "sk-ant-test-9876543210wxyz"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class Provider:
    """Answers each request with the status its key is given, and records what it was sent."""

    def __init__(self, statuses: dict[str, int | None]) -> None:
        self.statuses = statuses
        self.sent: list[keys.Probe] = []

    def __call__(self, probe: keys.Probe) -> int | None:
        self.sent.append(probe)
        headers = dict(probe.headers)
        key = headers.get("x-api-key") or headers["authorization"].removeprefix("Bearer ")
        return self.statuses[key]


def agent(name: str, **env: str) -> keys.Holder:
    return keys.Holder(name, env, {}, f"dd.py secret set {name}")


def test_each_provider_is_asked_to_list_its_models_with_the_key() -> None:
    anthropic = keys.probe("anthropic", KEY, None)
    assert anthropic.url.startswith(keys.ANTHROPIC_BASE + "/v1/models")
    assert ("x-api-key", KEY) in anthropic.headers
    for provider, base in keys.CHAT_BASES.items():
        chat = keys.probe(provider, KEY, None)
        assert chat.url == f"{base}/models"
        assert ("authorization", f"Bearer {KEY}") in chat.headers


def test_a_gateway_is_asked_in_place_of_the_provider() -> None:
    sent = keys.probe("anthropic", KEY, "http://127.0.0.1:4000/")
    assert sent.url.startswith("http://127.0.0.1:4000/v1/models")
    assert ("authorization", f"Bearer {KEY}") in sent.headers


def test_an_openai_compatible_key_needs_its_endpoint() -> None:
    with pytest.raises(DevError):
        keys.probe(keys.COMPATIBLE, KEY, None)
    found = keys.agent_keys(
        agent(
            "a",
            DD_MODEL_PROVIDER=keys.COMPATIBLE,
            DD_MODEL_API_KEY=KEY,
            DD_MODEL_BASE_URL="http://127.0.0.1:11434/v1",
        ),
        read,
    )
    assert [k.probe.url for k in found] == ["http://127.0.0.1:11434/v1/models"]


@pytest.mark.parametrize(
    ("status", "works"),
    [(200, True), (429, True), (401, False), (403, False), (500, False), (None, False)],
)
def test_only_an_accepted_key_works(status: int | None, works: bool) -> None:
    assert keys.verdict(status)[0] is works


def test_a_refused_key_fails_the_check_and_names_its_fix(
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = Provider({KEY: 200, OTHER: 401})
    holders = [agent("good", ANTHROPIC_API_KEY=KEY), agent("bad", ANTHROPIC_API_KEY=OTHER)]
    assert keys.check(holders, None, read, provider) == 1
    out = capsys.readouterr().out
    assert "dd.py secret set bad anthropic-api-key" in out
    assert "dd.py secret set good" not in out


def test_a_key_is_never_printed_whole(capsys: pytest.CaptureFixture[str]) -> None:
    keys.check([agent("a", ANTHROPIC_API_KEY=KEY)], None, read, Provider({KEY: 401}))
    out = capsys.readouterr().out
    assert KEY not in out
    assert KEY[-4:] in out


def test_a_key_held_by_several_agents_is_asked_about_once() -> None:
    provider = Provider({KEY: 200})
    holders = [agent(n, ANTHROPIC_API_KEY=KEY) for n in ("a", "b", "c")]
    assert keys.check(holders, None, read, provider) == 0
    assert len(provider.sent) == 1


def test_an_agent_without_a_key_or_through_the_broker_sends_nothing() -> None:
    provider = Provider({})
    holders = [agent("bare"), agent("brokered", DD_MODEL_BROKER_URL="http://127.0.0.1:8300")]
    assert keys.check(holders, None, read, provider) == 0
    assert provider.sent == []


def test_a_key_file_is_read_from_the_credentials_it_names(tmp_path: Path) -> None:
    (tmp_path / "anthropic-api-key").write_text(KEY + "\n")
    holder = keys.Holder(
        "a",
        {"ANTHROPIC_API_KEY_FILE": "anthropic-api-key"},
        {"anthropic-api-key": tmp_path / "anthropic-api-key"},
        "fix",
    )
    assert keys.read_key(holder, "ANTHROPIC_API_KEY", read) == KEY


@pytest.mark.parametrize("content", [None, ""])
def test_a_key_file_missing_or_empty_fails_the_check(tmp_path: Path, content: str | None) -> None:
    if content is not None:
        (tmp_path / "k").write_text(content)
    holder = keys.Holder("a", {"ANTHROPIC_API_KEY_FILE": "k"}, {}, "fix", tmp_path)
    assert keys.check([holder], None, read, Provider({})) == 1


def test_development_reads_each_agents_own_settings_and_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = tmp_path / "local"
    (local / "agents").mkdir(parents=True)
    (local / "credentials").mkdir()
    agents = tmp_path / "agents.yaml"
    agents.write_text(
        "agents:\n  - name: one\n    url: http://127.0.0.1:8101/\n"
        "  - name: two\n    url: http://127.0.0.1:8102/\n"
    )
    (local / "agents" / "one.env").write_text("ANTHROPIC_API_KEY_FILE=one-anthropic-api-key\n")
    (local / "credentials" / "one-anthropic-api-key").write_text(KEY)
    monkeypatch.setattr(paths, "AGENTS_CONFIG", agents)
    monkeypatch.setattr(paths, "AGENTS_ENV", local / "agents.env")
    monkeypatch.setattr(paths, "AGENT_ENV_DIR", local / "agents")
    monkeypatch.setattr(paths, "CREDENTIALS_DIR", local / "credentials")
    found = [k for h in keys.dev_holders() for k in keys.agent_keys(h, read)]
    assert [(k.holder, k.value) for k in found] == [("one", KEY)]


class VmFiles(System):
    """A VM laid out under a temporary directory, as root sees it."""

    def __init__(self, root: bool = True) -> None:
        self.root = root

    def run(self, *cmd: str) -> Done:
        return Done(0, "")

    def is_root(self) -> bool:
        return self.root


@pytest.fixture
def vm(tmp_path: Path) -> Vm:
    """An agent with its key as a systemd credential, and a broker that goes through a gateway."""
    found = Vm(etc=tmp_path / "etc", unit_dir=tmp_path / "units", root=tmp_path / "opt")
    (found.etc / "agents").mkdir(parents=True)
    (found.root / "current" / "deploy" / "agents").mkdir(parents=True)
    held = found.credentials / "writer"
    held.mkdir(parents=True)
    (held / "anthropic-api-key").write_text(KEY)
    (found.credentials / "model-broker").mkdir()
    (found.credentials / "model-broker" / "gateway-api-key").write_text(OTHER)
    found.unit_dir.mkdir()
    (found.unit_dir / "data-director.target").write_text(
        "[Unit]\nWants=data-director-agent@writer.service data-director-agent@plain.service\n"
    )
    dropin = found.unit_dir / "data-director-agent@writer.service.d"
    dropin.mkdir()
    (dropin / "credentials.conf").write_text(
        f"[Service]\nLoadCredential=anthropic-api-key:{held / 'anthropic-api-key'}\n"
        "Environment=ANTHROPIC_API_KEY_FILE=anthropic-api-key\n"
    )
    (found.unit_dir / keys.BROKER_UNIT).write_text("[Service]\n")
    broker = found.unit_dir / f"{keys.BROKER_UNIT}.d"
    broker.mkdir()
    (broker / "llm-gateway.conf").write_text(
        "[Service]\n"
        f"LoadCredential=gateway-api-key:{found.credentials / 'model-broker' / 'gateway-api-key'}\n"
        "Environment=ANTHROPIC_API_KEY_FILE=gateway-api-key\n"
        "Environment=OPENAI_API_KEY_FILE=gateway-api-key\n"
    )
    (found.etc / "model-broker.env").write_text(
        "DD_BROKER_DEPLOYMENT_BASE_URL=http://127.0.0.1:4000\n"
    )
    return found


def test_a_vm_checks_each_agents_credential_and_the_brokers_gateway_key(vm: Vm) -> None:
    agents, broker = keys.vm_holders(VmFiles(), vm)
    assert [h.name for h in agents] == ["plain", "writer"]
    provider = Provider({KEY: 200, OTHER: 401})
    assert keys.check(agents, broker, read, provider) == 1
    urls = {p.url.split("?")[0] for p in provider.sent}
    assert urls == {f"{keys.ANTHROPIC_BASE}/v1/models", "http://127.0.0.1:4000/v1/models"}


def test_a_vm_refuses_anyone_but_root(vm: Vm) -> None:
    with pytest.raises(DevError):
        keys.vm_holders(VmFiles(root=False), vm)


def test_dd_py_offers_the_command() -> None:
    import dd

    assert "keys" in dd.COMMANDS
