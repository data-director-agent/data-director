"""Serve one agent over A2A (docs/specs/agents.md). With `dd_sdk.delegate`, one of the SDK's two
importers of `a2a` (docs/specs/orchestration.md).

`app(agent, base_url)` is a Starlette application with the agent card at
`/.well-known/agent-card.json` and the JSON-RPC binding at `/a2a`. `main(build)` is the console
script every agent package exposes (`<agent> serve --port N`); with `--reload`, for development, it
restarts the agent whenever a file in its package or in the SDK changes, its prompts included.

Per request the server starts an isolated tracer, parents it to the `traceparent` the harness
sent, runs the agent in a worker thread, and returns the result with the spans the agent emitted.
A run holds its thread until the agent returns, model calls included, so the server's own pool of
`DD_AGENT_THREADS` threads (`invocation_threads`) is how many invocations it runs at once.
It does no governance: the harness's conductor applies the policy gate, the input check and the
grounding linter to whatever comes back.

`request_handler` is the A2A request handler this server and the harness's
(`dd_harness.transport.a2a`) both use. It answers `message/send` alone: A2A's task methods (get,
list, cancel, subscribe) are refused, a message may not name an earlier task, and a task is
forgotten once it ends. Callers are not authenticated to the SDK's task store, so a stored task
would otherwise be readable by any caller, with the request, the reply and the message metadata (a
delegation grant included) (docs/specs/transport.md). The SDK's routes refuse a request whose
`A2A-Version` is not of major version 1, and the handler refuses one that does not request each
extension the card marks `required`: an agent's card requires `EXTENSION_URI`, which only a client
that reads the agent's spec, the harness, asks for.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import functools
import importlib
import os
import sys
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from a2a.helpers import get_data_parts, new_data_part, new_task_from_user_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.context import ServerCallContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentInterface,
    AgentSkill,
    CancelTaskRequest,
    GetTaskRequest,
    ListTasksRequest,
    ListTasksResponse,
    Message,
    SendMessageRequest,
    SubscribeToTaskRequest,
    Task,
    TaskState,
)
from a2a.utils.errors import (
    ExtensionSupportRequiredError,
    InvalidParamsError,
    UnsupportedOperationError,
)
from google.protobuf.json_format import MessageToDict
from opentelemetry import context as otel_context
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.applications import Starlette

from dd_sdk import delegate as delegation
from dd_sdk.agent import Agent, AgentResult, RunContext, describe, typed_request
from dd_sdk.contract.models import InvocationRequest
from dd_sdk.credentials import ConfigError
from dd_sdk.model import bind_grant
from dd_sdk.model_account import accounted
from dd_sdk.tools import Tools, ToolsGrant
from dd_sdk.tracing import make_tracing
from dd_sdk.wire import (
    A2A_BINDING,
    A2A_VERSION,
    ARTIFACT_NAME,
    EXTENSION_URI,
    JSONRPC_PATH,
    META_INPUT_HASH,
    META_INPUT_REF,
    META_MODEL_GRANT,
    META_SETTINGS,
    META_TRACEPARENT,
    reply_to_document,
)

if TYPE_CHECKING:
    from dd_sdk.tools_client import ClientFactory as ToolsClientFactory

# The exit status for a configuration error. systemd units do not restart on it
# (`RestartPreventExitStatus=`): the agent would only stop again.
EXIT_CONFIG = 2
# How many invocations one agent service runs at once (`invocation_threads`). Each holds a worker
# thread while the agent waits on its model, so asyncio's default pool, min(32, CPUs + 4) threads,
# would cap a model-backed agent at a handful of conversations (#1423).
THREADS_ENV = "DD_AGENT_THREADS"
DEFAULT_THREADS = 64


def invocation_threads(environ: Mapping[str, str] = os.environ) -> int:
    """`DD_AGENT_THREADS`, a positive whole number, or `DEFAULT_THREADS` if it is unset."""
    given = environ.get(THREADS_ENV, "").strip()
    if not given:
        return DEFAULT_THREADS
    try:
        threads = int(given)
    except ValueError:
        threads = 0
    if threads < 1:
        raise ConfigError(f"{THREADS_ENV} must be a positive whole number, not {given!r}")
    return threads


def agent_card(agent: Agent, base_url: str) -> AgentCard:
    spec = agent.spec
    entry = describe(spec)
    return AgentCard(
        name=spec.agent_id,
        description=spec.description,
        version=spec.version,
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        capabilities=AgentCapabilities(
            # An agent answers once, with its finished envelope; the conductor checks the whole
            # envelope before anything is shown. TODO(#159) covers streaming replies to the shell.
            streaming=False,
            extensions=[
                AgentExtension(
                    uri=EXTENSION_URI,
                    description="Data Director agent specification (dd_sdk.agent.describe).",
                    required=True,
                    params=entry,
                )
            ],
        ),
        supported_interfaces=[
            AgentInterface(
                protocol_binding=A2A_BINDING,
                url=base_url.rstrip("/") + JSONRPC_PATH,
                protocol_version=A2A_VERSION,
            )
        ],
        skills=[
            AgentSkill(
                id=spec.agent_id,
                name=spec.agent_id,
                description=spec.description,
                tags=[
                    "data-director",
                    f"grounding:{spec.grounding_mode.value}",
                    *(f"accepts:{name}" for name in entry["accepts"]),
                ],
            )
        ],
    )


def run_traced(
    agent: Agent,
    request: InvocationRequest,
    metadata: dict[str, Any],
    delegate_client_factory: delegation.ClientFactory = delegation.default_client,
    tools_client_factory: ToolsClientFactory | None = None,
) -> dict[str, Any]:
    """Run the agent under a tracer parented to the caller's span; return the artifact body.

    If the harness sent a delegation grant (docs/specs/orchestration.md), the agent's context
    carries a `delegate` bound to it; if it sent a tools grant (docs/specs/agents.md), the context
    carries `tools` bound to that. If it sent a model grant (docs/specs/model-accounts.md), the
    context carries it and it is bound to the run (`dd_sdk.model.bind_grant`), so the SDK's model
    clients send it to the broker. If the agent raises because the broker refused a person's own
    model account, the run ends `abstained` with the reason code (`dd_sdk.model_account.accounted`).
    Any other exception from the agent propagates; the executor turns it into a failed task.
    """
    tracing = make_tracing(service_name=agent.spec.agent_id)
    parent = TraceContextTextMapPropagator().extract(
        {META_TRACEPARENT: str(metadata.get(META_TRACEPARENT, ""))}
    )
    grant = delegation.DelegationGrant.from_metadata(metadata)
    sent = metadata.get(META_MODEL_GRANT)
    model_grant = sent if isinstance(sent, str) and sent else None
    settings = _settings(metadata.get(META_SETTINGS))
    token = otel_context.attach(parent)
    try:
        with bind_grant(model_grant):
            result: AgentResult = accounted(
                lambda: agent.run(
                    typed_request(agent.spec, request),
                    RunContext(
                        tracer=tracing.tracer,
                        input_ref=str(metadata.get(META_INPUT_REF, "")),
                        input_hash=str(metadata.get(META_INPUT_HASH, "")),
                        delegate=(
                            delegation.HarnessDelegate(
                                grant=grant,
                                parent=request,
                                tracer=tracing.tracer,
                                client_factory=delegate_client_factory,
                            )
                            if grant is not None
                            else None
                        ),
                        model_grant=model_grant,
                        settings=settings,
                        tools=_tools(ToolsGrant.from_metadata(metadata), tools_client_factory),
                    ),
                )
            )
    finally:
        otel_context.detach(token)
        spans = [s.to_json(indent=None) for s in tracing.memory.get_finished_spans()]
        tracing.shutdown()
    return reply_to_document(result, spans)


def _tools(grant: ToolsGrant | None, factory: ToolsClientFactory | None) -> Tools | None:
    """The agent's `tools`, bound to `grant`. The client needs the SDK's `tools` extra, which is
    imported only when the harness sent a grant: an agent granted a server without it fails
    with an `ImportError` naming the extra, a configuration error."""
    if grant is None:
        return None
    try:
        from dd_sdk.tools_client import HarnessTools, default_client
    except ImportError as exc:
        raise ImportError(
            "the harness granted this agent MCP tools; install data-director-sdk[tools]"
        ) from exc
    return HarnessTools(grant=grant, client_factory=factory or default_client)


class AgentServerExecutor(AgentExecutor):
    def __init__(
        self,
        agent: Agent,
        delegate_client_factory: delegation.ClientFactory = delegation.default_client,
        tools_client_factory: ToolsClientFactory | None = None,
        threads: int = DEFAULT_THREADS,
    ) -> None:
        self.agent = agent
        self.delegate_client_factory = delegate_client_factory
        self.tools_client_factory = tools_client_factory
        # Threads start as runs need them, up to `threads`, and are kept for later runs.
        self.pool = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="dd-agent")

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        message = context.message
        if message is None:
            raise ValueError("A2A request carried no message")
        task = context.current_task or new_task_from_user_message(message)
        if not context.current_task:
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.start_work()

        inputs: list[Any] = get_data_parts(message.parts)
        if len(inputs) != 1:
            await updater.failed(
                updater.new_agent_message(
                    [new_data_part({"error": f"expected exactly one data part, got {len(inputs)}"})]
                )
            )
            return
        metadata = MessageToDict(message.metadata) if message.HasField("metadata") else {}
        try:
            request = InvocationRequest.model_validate(inputs[0])
            # As `asyncio.to_thread` would, but in this server's own pool (`THREADS_ENV`).
            run = functools.partial(
                run_traced,
                self.agent,
                request,
                metadata,
                self.delegate_client_factory,
                self.tools_client_factory,
            )
            body = await asyncio.get_running_loop().run_in_executor(
                self.pool, contextvars.copy_context().run, run
            )
        except Exception as exc:  # noqa: BLE001 — reported to the conductor, which records it
            await updater.failed(
                updater.new_agent_message(
                    [new_data_part({"error": f"{type(exc).__name__}: {exc}"})]
                )
            )
            return
        await updater.add_artifact(
            [new_data_part(body, media_type="application/json")], name=ARTIFACT_NAME
        )
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("invocations are synchronous; nothing to cancel")


# A task in one of these states has ended: nothing further is sent for it.
ENDED = frozenset(
    {
        TaskState.TASK_STATE_COMPLETED,
        TaskState.TASK_STATE_FAILED,
        TaskState.TASK_STATE_CANCELED,
        TaskState.TASK_STATE_REJECTED,
    }
)
ONE_SHOT = "this server answers message/send alone; it keeps no task to get, list, cancel or follow"


class TransientTaskStore(InMemoryTaskStore):
    """Holds a task only while it runs, and forgets it once it has ended."""

    async def save(self, task: Task, context: ServerCallContext) -> None:
        if task.status.state in ENDED:
            await self.delete(task.id, context)
        else:
            await super().save(task, context)


def unrequested(card: AgentCard, requested: Iterable[str]) -> list[str]:
    """The extensions `card` marks `required` that a request did not ask for in
    `A2A-Extensions`, in the card's order."""
    asked = set(requested)
    return [e.uri for e in card.capabilities.extensions if e.required and e.uri not in asked]


class OneShotRequestHandler(DefaultRequestHandler):
    """`message/send` and nothing else, each message a task of its own (`ONE_SHOT`). A message
    that does not request every extension the card marks `required` is refused, as A2A asks
    (`ExtensionSupportRequiredError`); the SDK leaves that check to the server."""

    def __init__(self, agent_executor: AgentExecutor, agent_card: AgentCard) -> None:
        super().__init__(
            agent_executor=agent_executor, task_store=TransientTaskStore(), agent_card=agent_card
        )
        self.card = agent_card

    async def on_message_send(
        self, params: SendMessageRequest, context: ServerCallContext
    ) -> Message | Task:
        if missing := unrequested(self.card, context.requested_extensions):
            raise ExtensionSupportRequiredError(
                message=f"request the extensions this agent requires: {', '.join(missing)}"
            )
        if params.message.task_id:
            raise InvalidParamsError(message="a message may not name an earlier task")
        answered: Message | Task = await super().on_message_send(params, context)
        return answered

    async def on_get_task(self, params: GetTaskRequest, context: ServerCallContext) -> Task | None:
        raise UnsupportedOperationError(message=ONE_SHOT)

    async def on_list_tasks(
        self, params: ListTasksRequest, context: ServerCallContext
    ) -> ListTasksResponse:
        raise UnsupportedOperationError(message=ONE_SHOT)

    async def on_cancel_task(
        self, params: CancelTaskRequest, context: ServerCallContext
    ) -> Task | None:
        raise UnsupportedOperationError(message=ONE_SHOT)

    async def on_subscribe_to_task(
        self, params: SubscribeToTaskRequest, context: ServerCallContext
    ) -> AsyncGenerator[Any]:
        # An async generator, as the base's is, which the dispatcher iterates: it yields nothing.
        nothing: tuple[Any, ...] = ()
        for event in nothing:
            yield event
        raise UnsupportedOperationError(message=ONE_SHOT)


def request_handler(executor: AgentExecutor, card: AgentCard) -> DefaultRequestHandler:
    """The A2A request handler for `executor` behind `card` (`OneShotRequestHandler`)."""
    return OneShotRequestHandler(executor, card)


def app(
    agent: Agent,
    base_url: str = "http://127.0.0.1:8100",
    delegate_client_factory: delegation.ClientFactory = delegation.default_client,
    tools_client_factory: ToolsClientFactory | None = None,
    threads: int | None = None,
) -> Starlette:
    """`delegate_client_factory` gives the httpx client a delegation agent uses to call the
    harness back, and `tools_client_factory` the one an agent calls the tool gateway with; tests
    bind both to the harness's in-process app. `threads` is how many invocations run at once,
    `invocation_threads()` if not given."""
    card = agent_card(agent, base_url)
    executor = AgentServerExecutor(
        agent,
        delegate_client_factory,
        tools_client_factory,
        invocation_threads() if threads is None else threads,
    )
    handler = request_handler(executor, card)
    return Starlette(
        routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, JSONRPC_PATH)]
    )


def _settings(sent: object) -> dict[str, str]:
    """The settings the harness sent, keeping only string names with string values; anything else
    is dropped, and the agent's card defaults apply (`dd_sdk.agent.setting`)."""
    if not isinstance(sent, dict):
        return {}
    return {k: v for k, v in sent.items() if isinstance(k, str) and isinstance(v, str)}


# How `--reload` hands the agent to the reloaded worker, which uvicorn starts from an import string.
BUILD_ENV = "DD_SERVE_BUILD"
BASE_URL_ENV = "DD_SERVE_BASE_URL"
# The files whose change restarts an agent: its code, its prompts and its configuration.
RELOAD_INCLUDES = ["*.py", "*.md", "*.yaml", "*.yml", "*.json"]


def reloadable_app() -> Starlette:
    """The application `main` serves under `--reload`, built afresh in each reloaded worker from
    the `build` that `BUILD_ENV` names (`module:function`)."""
    module, _, name = os.environ[BUILD_ENV].partition(":")
    build: Callable[[], Agent] = getattr(importlib.import_module(module), name)
    return app(build(), os.environ[BASE_URL_ENV])


def _package_dir(build: Callable[[], Agent]) -> str:
    return str(Path(importlib.import_module(build.__module__).__file__ or "").parent)


def main(build: Callable[[], Agent], argv: list[str] | None = None) -> int:
    """Console script for an agent package: `<agent> serve [--host H] [--port N]`.

    A `ConfigError` from `build` is printed as one line and the script exits with `EXIT_CONFIG`,
    before any port is opened."""
    import uvicorn

    try:
        agent = build()
        threads = invocation_threads()
    except ConfigError as exc:
        sys.stderr.write(f"{Path(sys.argv[0]).name}: {exc}\n")
        return EXIT_CONFIG
    parser = argparse.ArgumentParser(prog=agent.spec.agent_id, description=agent.spec.description)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("serve", help="serve this agent over A2A")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8100)
    p.add_argument(
        "--public-url",
        default=None,
        help="the base URL the agent card advertises, if not http://HOST:PORT",
    )
    p.add_argument(
        "--reload",
        action="store_true",
        help="restart when the agent's files change; for development",
    )
    args = parser.parse_args(argv)
    base_url = args.public_url or f"http://{args.host}:{args.port}"
    if not args.reload:
        uvicorn.run(app(agent, base_url, threads=threads), host=args.host, port=args.port)
        return 0
    os.environ[BUILD_ENV] = f"{build.__module__}:{build.__qualname__}"
    os.environ[BASE_URL_ENV] = base_url
    uvicorn.run(
        f"{__name__}:reloadable_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=True,
        reload_dirs=[_package_dir(build), str(Path(__file__).parent)],
        reload_includes=RELOAD_INCLUDES,
    )
    return 0
