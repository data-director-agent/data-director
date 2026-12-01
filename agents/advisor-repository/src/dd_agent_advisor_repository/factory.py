"""Factory and console script for the repository advisor.

`build` assembles the agent from its own environment variables (documented in
`config/examples/agents.env`):

- FAIRsharing's database records are read through the tool gateway when the institutional
  profile grants the agent the `fairsharing` tool server (`tool_servers`), else from the
  committed snapshot (`gateway.py`). No environment variable chooses this: the retired
  `DD_REPOSITORY_RETRIEVAL=live` is a configuration error that says so. re3data is always read
  from the registry built from its pinned export (`registry.py`, `dd-sources prepare`), and the
  repositories it does not list from DataCite's committed snapshot (`datacite.py`).
- `DD_REPOSITORY_EXPLAINER`: `model` (default), which has a model write the rationale
  (`anthropic`, its older name, still works), or `template`, which writes it from a template and
  needs no key.
- The model's provider, id and key: as for every advisor (docs/guide/operations/ai-models.md).

An unknown value, or an unusable model setting, is a configuration error
(`ConfigError`), and `dd-advisor-repository serve` stops at start-up: with the setting unset and
no model key, the error says to set `DD_REPOSITORY_EXPLAINER=template` to run without a model.
With the model explainer the spec declares the model it sends data to (`AgentSpec.models`).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace

from dd_agent_advisor_repository.agent import RepositoryAgent
from dd_agent_advisor_repository.datacite import DataciteRegistry, Registries
from dd_agent_advisor_repository.explain import (
    DEFAULT_MODEL,
    Explainer,
    ModelExplainer,
    TemplateExplainer,
)
from dd_agent_advisor_repository.snapshot import FairsharingSnapshot, Re3dataRegistry
from dd_sdk import serve
from dd_sdk.credentials import ConfigError
from dd_sdk.model import declared
from dd_sdk.model_provider import optional_model

SWITCH = "DD_REPOSITORY_EXPLAINER"


def build_explainer(env: Mapping[str, str]) -> Explainer:
    model = optional_model(env, SWITCH, default_model=DEFAULT_MODEL)
    return TemplateExplainer() if model is None else ModelExplainer(model)


def build(env: Mapping[str, str] | None = None) -> RepositoryAgent:
    """The factory `main` serves. `env` defaults to the process environment."""
    env = os.environ if env is None else env
    explainer = build_explainer(env)
    choice = env.get("DD_REPOSITORY_RETRIEVAL", "snapshot")
    if choice != "snapshot":
        raise ConfigError(
            f"DD_REPOSITORY_RETRIEVAL={choice!r}: the adviser no longer asks FAIRsharing itself. "
            "Grant it the fairsharing tool server in the institutional profile (tool_servers) "
            "and unset DD_REPOSITORY_RETRIEVAL."
        )
    repositories = Registries(Re3dataRegistry(), DataciteRegistry())
    agent = RepositoryAgent(repositories, FairsharingSnapshot(), explainer)
    if isinstance(explainer, ModelExplainer):
        agent.spec = replace(agent.spec, models=(declared(explainer.model),))
    return agent


def main() -> int:
    """Console script: serve the repository advisor over A2A (`dd_sdk.serve`)."""
    return serve.main(build)
