"""The roster's states, and why each advisor is a separate agent, checked across every in-tree
agent (docs/specs/agents.md, invariants 13 to 15).

Each agent's own tests check its own "Mock." prefix, or its absence. This module checks the rest of
the two rules for the whole roster at once, from the cards themselves: that every in-tree agent is
placed in one state by the roster table in the spec, that a mock and a model-backed alpha each have what their rule asks, that an
alpha's `template` path declares no model, and that the tests of a mock or an alpha substantiate
no Blueprint requirement. Whether an outcome statement states a `Document` payload's limitations
is prose, and is not checked here.

It also checks the table of why each advisor is separate: that every advisor but a mock meets a
criterion of the test for a separate agent or is under review with its issue, and, for each criterion a card or
package can show, that the advisor shows it. Whether an advisor needs a fresh context is a
judgement, and is not checked here.
"""

from __future__ import annotations

import ast
import functools
import importlib
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from packaging.version import Version

from dd_sdk.agent import AgentSpec
from dd_sdk.contract.models import GroundingMode
from dd_sdk.credentials import ConfigError

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / "agents"
REGISTER = ROOT / "docs" / "requirements.yaml"
SPEC = ROOT / "docs" / "specs" / "agents.md"

MOCK, ALPHA, PERSONA, BY_DESIGN = "mock", "alpha", "persona", "by design"

# The first words of each row of the roster table in docs/specs/agents.md, and the state it gives.
STATES: Mapping[str, str] = {
    "Mock": MOCK,
    "Model-backed alpha": ALPHA,
    "Persona": PERSONA,
    "Deterministic by design": BY_DESIGN,
}
ROW = re.compile(rf"^\| ({'|'.join(STATES)})\b[^|]*\|([^|]*)\|$", re.MULTILINE)


def _roster(spec: str) -> dict[str, str]:
    """Every in-tree agent's state, as the roster table in the spec gives it. The table is the one
    place a state is written down, so that a new agent's state is a decision and not an accident."""
    roster: dict[str, str] = {}
    for label, cell in ROW.findall(spec):
        for agent_id in re.findall(r"`([\w.]+)`", cell):
            assert agent_id not in roster, f"{agent_id}: in more than one row of the roster table"
            roster[agent_id] = STATES[label]
    return roster


SPEC_TEXT = SPEC.read_text(encoding="utf-8")
ROSTER: Mapping[str, str] = _roster(SPEC_TEXT)
ROW_LABELS = [label for label, _ in ROW.findall(SPEC_TEXT)]

GRANT, FRESH, EVALUATION, WRITES = "grant", "fresh context", "evaluation", "writes"
UNDER_REVIEW = "under review"

# The first cell of each row of the table "Why each advisor is separate", and the criterion it
# names (docs/specs/agents.md, The roster).
CRITERIA: Mapping[str, str] = {
    "Its own grant": GRANT,
    "A fresh context": FRESH,
    "Its own evaluation": EVALUATION,
    "It writes for a person to decide": WRITES,
    "Under review": UNDER_REVIEW,
}
CRITERION_ROW = re.compile(
    rf"^\| ({'|'.join(map(re.escape, CRITERIA))}) \|([^|]*)\|$", re.MULTILINE
)
# An advisor under review is followed by its marker and issue, as in "`advisor.x` <marker>(#123)".
UNDER_REVIEW_ENTRY = re.compile(r"`([\w.]+)` [A-Z]+\(#\d+\)")


def _criteria(spec: str) -> dict[str, frozenset[str]]:
    """Each listed advisor's criteria, as the table of why each advisor is separate gives them."""
    found: dict[str, set[str]] = {}
    for label, cell in CRITERION_ROW.findall(spec):
        for agent_id in re.findall(r"`([\w.]+)`", cell):
            found.setdefault(agent_id, set()).add(CRITERIA[label])
    return {agent_id: frozenset(criteria) for agent_id, criteria in found.items()}


SEPARATE: Mapping[str, frozenset[str]] = _criteria(SPEC_TEXT)
CRITERION_CELLS: Mapping[str, str] = {
    CRITERIA[label]: cell for label, cell in CRITERION_ROW.findall(SPEC_TEXT)
}

# Blueprint requirements a mock's or an alpha's tests still name, by agent. The list only shrinks:
# an entry that no longer occurs fails too.
KNOWN_EXCEPTIONS: Mapping[str, frozenset[str]] = {
    # TODO(#967): the Documentation Editor substantiates R5 while it is an alpha; it leaves alpha
    # on its evaluation set, or its tests drop the mark.
    "advisor.documentation": frozenset({"R5"}),
}


def _module(package: Path) -> str:
    """The one import package under the agent's `src/`."""
    (module,) = (p.name for p in (package / "src").iterdir() if (p / "__init__.py").is_file())
    return module


def _spec(package: Path) -> AgentSpec:
    """The one spec the package's `agent` module declares as a class attribute."""
    module = importlib.import_module(f"{_module(package)}.agent")
    specs = [
        spec
        for value in vars(module).values()
        if isinstance(value, type) and value.__module__ == module.__name__
        for spec in [getattr(value, "spec", None)]
        if isinstance(spec, AgentSpec)
    ]
    assert len(specs) == 1, f"{package.name}: expected one agent class, found {len(specs)}"
    return specs[0]


PACKAGES = sorted(p for p in AGENTS.iterdir() if (p / "pyproject.toml").is_file())
SPECS: dict[str, tuple[Path, AgentSpec]] = {
    spec.agent_id: (package, spec) for package in PACKAGES for spec in [_spec(package)]
}


def _in(state: str) -> list[str]:
    return sorted(agent_id for agent_id, s in ROSTER.items() if s == state)


def _assert_states_limitations(spec: AgentSpec) -> None:
    """The payload has a `limitations` slot, or is the core `Document`, whose outcome statement
    says them instead."""
    assert spec.payload is not None, f"{spec.agent_id}: an advisor with no payload"
    assert spec.payload.name == "Document" or "limitations" in spec.payload.json_schema.get(
        "properties", {}
    ), f"{spec.agent_id}: its payload does not state its limitations"


@functools.cache
def _blueprint() -> frozenset[str]:
    """The ids of the register's Blueprint requirements."""
    register = yaml.safe_load(REGISTER.read_text(encoding="utf-8"))
    return frozenset(e["id"] for e in register["requirements"] if e.get("source") == "blueprint")


def _blueprint_marks(package: Path) -> set[str]:
    """The Blueprint requirement ids that `pytest.mark.requirement(...)` names in the package's
    tests, whether on a test or as `pytestmark`."""
    named: set[str] = set()
    for path in (package / "tests").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "requirement"
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "mark"
            ):
                named |= {
                    a.value
                    for a in node.args
                    if isinstance(a, ast.Constant) and isinstance(a.value, str)
                }
    return named & _blueprint()


def test_the_roster_table_gives_every_state() -> None:
    # Every row is in the table, though one may name no agent: no in-tree agent is a mock now.
    assert set(ROW_LABELS) == set(STATES)
    assert set(ROSTER.values()) <= set(STATES.values())


@pytest.mark.requirement("DD-REGISTRY")
def test_every_in_tree_agent_has_a_state_in_the_roster() -> None:
    assert set(SPECS) == set(ROSTER)


@pytest.mark.requirement("DD-REGISTRY")
@pytest.mark.parametrize("agent_id", sorted(ROSTER))
def test_only_a_mock_says_it_is_a_mock(agent_id: str) -> None:
    _, spec = SPECS[agent_id]
    assert spec.description.startswith("Mock.") == (ROSTER[agent_id] == MOCK)


@pytest.mark.requirement("DD-GROUNDING-MODE")
@pytest.mark.parametrize("agent_id", _in(MOCK))
def test_a_mock_is_ungrounded_and_states_its_limitations(agent_id: str) -> None:
    _, spec = SPECS[agent_id]
    assert spec.grounding_mode is GroundingMode.NONE
    _assert_states_limitations(spec)
    assert spec.models == ()


@pytest.mark.requirement("DD-GROUNDING-MODE")
@pytest.mark.parametrize("agent_id", _in(ALPHA))
def test_a_model_backed_alpha_is_pre_release_grounded_and_states_its_limitations(
    agent_id: str,
) -> None:
    _, spec = SPECS[agent_id]
    assert Version(spec.version).is_prerelease, spec.version
    assert spec.grounding_mode in (GroundingMode.INPUT_ONLY, GroundingMode.RETRIEVAL)
    _assert_states_limitations(spec)


def _factory(agent_id: str) -> tuple[Callable[[Mapping[str, str]], Any], str]:
    """The alpha's `build` and the setting that chooses its `template` path, as the package's
    `factory` module declares them. Every alpha's model is on by default (Model-backed
    personas)."""
    package, _ = SPECS[agent_id]
    factory = importlib.import_module(f"{_module(package)}.factory")
    return factory.build, factory.SWITCH


@pytest.mark.requirement("DD-REGISTRY")
@pytest.mark.parametrize("agent_id", _in(ALPHA))
def test_an_alphas_template_path_runs_with_no_key_and_declares_no_model(agent_id: str) -> None:
    build, switch = _factory(agent_id)
    agent = build({switch: "template"})
    assert agent.spec.agent_id == agent_id
    assert agent.spec.models == ()


@pytest.mark.parametrize("agent_id", _in(ALPHA))
def test_an_alphas_model_is_on_by_default_and_says_how_to_run_without_it(agent_id: str) -> None:
    build, switch = _factory(agent_id)
    with pytest.raises(ConfigError, match=f"{switch}=template"):
        build({})


@pytest.mark.parametrize("agent_id", _in(MOCK) + _in(ALPHA))
def test_a_mock_or_an_alpha_substantiates_no_blueprint_requirement(agent_id: str) -> None:
    package, _ = SPECS[agent_id]
    assert _blueprint_marks(package) == KNOWN_EXCEPTIONS.get(agent_id, frozenset())


def test_every_known_exception_is_a_mock_or_an_alpha() -> None:
    assert set(KNOWN_EXCEPTIONS) <= set(_in(MOCK) + _in(ALPHA))


def _meeting(criterion: str) -> list[str]:
    return sorted(agent_id for agent_id, criteria in SEPARATE.items() if criterion in criteria)


def test_the_table_of_why_each_advisor_is_separate_gives_every_criterion() -> None:
    assert set(CRITERION_CELLS) == set(CRITERIA.values())


def test_every_advisor_meets_a_criterion_or_is_under_review() -> None:
    # A mock is a sketch (invariant 13): it names its criterion when it leaves the Mock row.
    advisors = {agent_id for agent_id in SPECS if agent_id.startswith("advisor.")}
    decided = {agent_id for agent_id in advisors if ROSTER[agent_id] != MOCK}
    assert decided <= set(SEPARATE) <= advisors


def test_an_advisor_under_review_names_its_issue_and_meets_no_criterion() -> None:
    cell = CRITERION_CELLS[UNDER_REVIEW]
    assert set(UNDER_REVIEW_ENTRY.findall(cell)) == set(re.findall(r"`([\w.]+)`", cell))
    for agent_id in _meeting(UNDER_REVIEW):
        assert SEPARATE[agent_id] == {UNDER_REVIEW}, agent_id


@pytest.mark.parametrize("agent_id", _meeting(GRANT))
def test_an_advisor_with_its_own_grant_declares_the_tools_it_uses(agent_id: str) -> None:
    _, spec = SPECS[agent_id]
    assert spec.tools, f"{agent_id}: no tools on its card for the profile to grant"


@pytest.mark.parametrize("agent_id", _meeting(EVALUATION))
def test_an_advisor_with_its_own_evaluation_commits_a_baseline(agent_id: str) -> None:
    package, _ = SPECS[agent_id]
    baseline = package / "src" / _module(package) / "evals" / "baseline.json"
    assert baseline.is_file(), f"{agent_id}: no committed evaluation baseline"


@pytest.mark.parametrize("agent_id", _meeting(WRITES))
def test_an_advisor_that_writes_for_a_person_returns_a_document_or_proposed_facts(
    agent_id: str,
) -> None:
    _, spec = SPECS[agent_id]
    assert spec.payload is not None, f"{agent_id}: an advisor with no payload"
    assert spec.payload.name == "Document" or "proposed_facts" in spec.payload.json_schema.get(
        "properties", {}
    ), f"{agent_id}: its payload is neither a document nor proposed facts"
