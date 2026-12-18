"""`dd.py keys`: ask each model provider whether the keys it was given still work.

`doctor` checks only that a key is in place. A key in place can still have been revoked, deleted
or disabled, or its account closed. Then the agent starts, and every run that calls a model fails.
This command sends each distinct key one request that lists the provider's models. That costs no
tokens, and it is the check the model broker makes before it stores a key
(broker/src/dd_broker/anthropic.py, `check_key`). Only the status is read, never the body, since
a provider's error text may quote the key, and a key is shown only by its last four characters.

It checks the keys of the agents (development: `config/local/`; a VM: each agent's settings and
its unit's credentials), and on a VM the model broker's deployment keys. An agent that calls
through the model broker holds no provider key, so it is listed as such and not checked. A
person's own key, which the broker keeps sealed, is checked when they enrol it, not here.

A key that works can still be refused a call when its account has run out of credit or its
gateway budget is spent: listing models does not tell. On a VM, only root can read the keys.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from ddtool import paths
from ddtool.common import PROVIDER_KEYS, DevError, agent_env, load_agents, parse_env
from ddtool.vm import System, Vm, require_vm, wanted_agents

REQUEST_TIMEOUT_S = 20  # as the broker's own check (dd_broker.anthropic.CHECK_TIMEOUT_S)
ANTHROPIC_VERSION = "2023-06-01"
# Where each provider lists its models, without a base URL of the holder's own. The Chat
# Completions providers list theirs at `{base}/models`, as dd_broker.chat_completions does.
ANTHROPIC_BASE = "https://api.anthropic.com"
CHAT_BASES = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}
COMPATIBLE = "openai-compatible"
BROKER_URL = "DD_MODEL_BROKER_URL"
# The broker's own settings and unit (deploy/systemd/data-director-model-broker.service).
BROKER = "model-broker"
BROKER_UNIT = "data-director-model-broker.service"
BROKER_BASE_URL = "DD_BROKER_DEPLOYMENT_BASE_URL"
# A gateway serves the OpenAI format below `/v1`, as LiteLLM does (dd_broker.chat_completions).
GATEWAY_PATH = "/v1"
# What a status says of a key, by status; any other is "no answer we can read".
WORKS = {200}
LIMITED = {429}  # rate limited: the key was accepted
VERDICTS = {
    401: "refused: the key is invalid, revoked, deleted or expired",
    403: "forbidden: the key is valid but may not list models, or its account is disabled",
}


@dataclass(frozen=True)
class Probe:
    """One request that lists models with a key: where it goes and what it sends."""

    url: str
    headers: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Key:
    """A key someone holds: who (`holder`), for which provider, the key and its request, and the
    fix if the provider refuses it."""

    holder: str
    provider: str
    value: str
    probe: Probe
    fix: str

    @property
    def shown(self) -> str:
        return f"····{self.value[-4:]}"


@dataclass(frozen=True)
class Holder:
    """Something that may hold model keys, with the settings it starts with and where a relative
    `*_FILE` is found: `files` maps a credential's name to its path, else it is in `directory`.
    `fix` is how to replace a key; for an agent, the command the key's file name completes."""

    name: str
    env: dict[str, str]
    files: dict[str, Path]
    fix: str
    directory: Path | None = None


# --- The request for each provider ---------------------------------------------------------


def probe(provider: str, key: str, base: str | None) -> Probe:
    """The request that lists models with `key` at the provider, or at `base` if the holder sends
    its calls there (a gateway, or an `openai-compatible` endpoint)."""
    if provider == "anthropic":
        headers = [("x-api-key", key), ("anthropic-version", ANTHROPIC_VERSION)]
        if base:  # a gateway such as LiteLLM takes its own key as a bearer token
            headers.append(("authorization", f"Bearer {key}"))
        root = (base or ANTHROPIC_BASE).rstrip("/")
        return Probe(f"{root}/v1/models?limit=1", tuple(headers))
    root = (base or CHAT_BASES.get(provider) or "").rstrip("/")
    if not root:
        raise DevError(f"{provider} has no endpoint of its own; set DD_MODEL_BASE_URL")
    return Probe(f"{root}/models", (("authorization", f"Bearer {key}"),))


def ask(request: Probe) -> int | None:
    """The status the provider answers `request` with, or None if it does not answer. The body
    is never read."""
    sent = urllib.request.Request(request.url, headers=dict(request.headers), method="GET")
    try:
        with urllib.request.urlopen(sent, timeout=REQUEST_TIMEOUT_S) as answer:
            status: int = answer.status
            return status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return None


# --- Who holds keys ------------------------------------------------------------------------


def read_key(holder: Holder, variable: str, read: Callable[[Path], str]) -> str | None:
    """`variable`'s key as `holder` would read it (dd_sdk.credentials.api_key): the value, or the
    file its `_FILE` names. None if neither is set. Raises DevError if the file cannot be read."""
    if value := (holder.env.get(variable) or "").strip():
        return value
    if not (named := holder.env.get(f"{variable}_FILE")):
        return None
    path = Path(named) if Path(named).is_absolute() else holder.files.get(named)
    if path is None and holder.directory is not None:
        path = holder.directory / named
    if path is None:
        raise DevError(f"{holder.name}: {variable}_FILE={named}, which no credential loads")
    try:
        key = read(path).strip()
    except OSError as exc:
        raise DevError(f"{holder.name}: cannot read {path}: {exc.strerror}") from None
    if not key:
        raise DevError(f"{holder.name}: {path} is empty")
    return key


def agent_keys(holder: Holder, read: Callable[[Path], str]) -> list[Key]:
    """The model key an agent calls its provider with; none if it calls through the broker."""
    if (holder.env.get(BROKER_URL) or "").strip():
        return []
    provider = holder.env.get("DD_MODEL_PROVIDER") or "anthropic"
    variable = PROVIDER_KEYS.get(provider, PROVIDER_KEYS["anthropic"])
    if (key := read_key(holder, variable, read)) is None:
        return []
    base_var = "DD_MODEL_BASE_URL" if provider == COMPATIBLE else f"{provider.upper()}_BASE_URL"
    base = (holder.env.get(base_var) or "").strip() or None
    fix = f"{holder.fix} {variable.lower().replace('_', '-')}"
    return [Key(holder.name, provider, key, probe(provider, key, base), fix)]


def broker_keys(holder: Holder, read: Callable[[Path], str]) -> list[Key]:
    """The deployment's key for each provider it pays for, as the broker reads them
    (dd_broker.settings). Through a gateway, each is the broker's key for the gateway."""
    gateway = (holder.env.get(BROKER_BASE_URL) or "").strip().rstrip("/") or None
    found = []
    for provider, variable in PROVIDER_KEYS.items():
        if (key := read_key(holder, variable, read)) is None:
            continue
        if gateway is None and provider == COMPATIBLE:
            continue  # paid for only through a gateway; the broker refuses it otherwise
        if gateway is None:
            base = None
        else:
            base = gateway if provider == "anthropic" else gateway + GATEWAY_PATH
        found.append(Key(holder.name, provider, key, probe(provider, key, base), holder.fix))
    return found


def brokered(holder: Holder) -> bool:
    return bool((holder.env.get(BROKER_URL) or "").strip())


def dev_holders() -> list[Holder]:
    """Every agent in app/config/agents.yaml, with its development settings."""
    return [
        Holder(
            agent.name,
            agent_env(agent),
            {},
            f"uv run scripts/dd.py secret set {agent.name}",
            paths.CREDENTIALS_DIR,
        )
        for agent in load_agents()
    ]


def unit_settings(
    system: System, env_files: Iterable[Path], dropins: Path
) -> tuple[dict[str, str], dict[str, Path]]:
    """What a unit starts with: `Environment=` from its drop-ins, overridden by its environment
    files, as systemd orders them, and each `LoadCredential=` name with its file."""
    env: dict[str, str] = {}
    files: dict[str, Path] = {}
    conf = sorted(dropins.glob("*.conf")) if system.exists(dropins) else []
    for path in conf:
        for line in system.read(path).splitlines() if system.readable(path) else []:
            key, _, value = line.strip().partition("=")
            if key == "Environment":
                name, _, setting = value.strip().strip('"').partition("=")
                env[name] = setting
            elif key == "LoadCredential":
                name, _, file = value.partition(":")
                files[name] = Path(file)
    for path in env_files:
        if system.readable(path):
            env |= parse_env(system.read(path), str(path))
    return env, files


def vm_holders(system: System, vm: Vm) -> tuple[list[Holder], Holder | None]:
    """Every agent data-director.target starts, and the model broker if it is installed."""
    require_vm(system, vm)
    if not system.is_root():
        raise DevError("only root can read the keys: run `sudo data-director keys`")
    agents = []
    for name in sorted(wanted_agents(system, vm)):
        env, files = unit_settings(
            system,
            [vm.current / "deploy" / "agents" / f"{name}.env", vm.agents_env, vm.agent_env(name)],
            vm.unit_dir / f"data-director-agent@{name}.service.d",
        )
        agents.append(Holder(name, env, files, f"sudo data-director secret set {name}"))
    if not system.exists(vm.unit_dir / BROKER_UNIT):
        return agents, None
    env, files = unit_settings(
        system, [vm.etc / "model-broker.env"], vm.unit_dir / f"{BROKER_UNIT}.d"
    )
    fix = f"replace the file in {vm.credentials / BROKER} (docs/guide/operations/model-broker.md)"
    return agents, Holder(BROKER, env, files, fix)


# --- The report ----------------------------------------------------------------------------


def verdict(status: int | None) -> tuple[bool, str]:
    """Whether a key with this answer works, and what to say of it."""
    if status in WORKS:
        return True, "works"
    if status in LIMITED:
        return True, "works (rate limited just now)"
    if status is None:
        return False, "no answer: the endpoint could not be reached"
    return False, VERDICTS.get(status, f"unexpected answer, HTTP {status}")


def check(
    agents: list[Holder],
    broker: Holder | None,
    read: Callable[[Path], str],
    send: Callable[[Probe], int | None] = ask,
) -> int:
    """Check every key the holders hold, each distinct request once, and print one line for each.
    Returns 1 if any key fails or cannot be read, else 0."""
    failed = False
    keys: list[Key] = []
    for holder in [*agents, *([broker] if broker else [])]:
        try:
            keys += (broker_keys if holder is broker else agent_keys)(holder, read)
        except DevError as exc:
            print(f"FAIL  {exc}")
            failed = True
        if holder is not broker and brokered(holder):
            print(f"--    {holder.name}: calls through the model broker, which holds its key")
    answers: dict[Probe, int | None] = {}
    for key in keys:
        if key.probe not in answers:
            answers[key.probe] = send(key.probe)
        works, said = verdict(answers[key.probe])
        print(f"{'ok' if works else 'FAIL':<5} {key.holder}: {key.provider} key {key.shown} {said}")
        if not works:
            print(f"      fix: {key.fix}")
            failed = True
    if not keys:
        print("no model keys to check")
    return 1 if failed else 0


def keys(target: str) -> int:
    """`dd.py keys`: check every model key of the instance `target` names."""
    if target == "vm":
        system = System()
        agents, broker = vm_holders(system, Vm())
        return check(agents, broker, system.read)
    return check(dev_holders(), None, lambda path: path.read_text(encoding="utf-8"))
