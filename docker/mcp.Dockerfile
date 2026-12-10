# One MCP server's image (#1626): the server and what it requires, from uv.lock, with no toolchain.
# It speaks MCP over stdio, for a client that starts it with `docker run -i`:
#
#   docker run -i --rm ghcr.io/data-director-agent/mcp-spdx
#   docker run -i --rm ghcr.io/data-director-agent/mcp-pid datacite
#
# MEMBER is the server's directory (`mcp-spdx`); the image's command is its console script of the
# same name as its distribution, with `stdio`, and any arguments `docker run` adds follow. The
# `io.modelcontextprotocol.server.name` label is how the MCP Registry checks that whoever lists
# the image owns it (scripts/mcp_registry.py). Data a server builds at install from a source whose
# terms do not allow redistribution (the Library of Congress's format descriptions) or that is too
# large to ship (the OpenAlex journal index) is never in the image: mount a build instead, as the
# server's README says.
#
# CI builds and publishes it (.github/workflows/mcp-images.yml); RELEASING.md says how.
#
#   docker build -f docker/mcp.Dockerfile --build-arg MEMBER=mcp-spdx -t mcp-spdx .

ARG MEMBER

FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim@sha256:7cf77f594be8042dab6daa9fe326f90962252268b4f120a7f5dccce4d947e6c1 AS build
ARG MEMBER
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/mcp
WORKDIR /src
COPY . .
# The server and only what it requires, installed as wheels rather than linked to the source.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --package "data-director-${MEMBER}" \
    && ln -s "/opt/mcp/bin/data-director-${MEMBER}" /opt/mcp/bin/mcp-server \
    && /opt/mcp/bin/mcp-server --help > /dev/null

# The Python the uv image is built on, so the virtual environment's interpreter is at the same path.
FROM python:3.14.10-slim-bookworm@sha256:3fe1a0b6c2d6b2ebb572906cdabeca75aeb558c0c17db5ffefbcf8094871c32b

ARG MEMBER
ARG REVISION=""
ARG VERSION=""
LABEL org.opencontainers.image.title="data-director-${MEMBER}" \
      org.opencontainers.image.description="The Data Director's ${MEMBER} MCP server, over stdio" \
      org.opencontainers.image.source="https://github.com/data-director-agent/data-director" \
      org.opencontainers.image.url="https://github.com/data-director-agent/data-director/tree/main/${MEMBER}" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.version="${VERSION}" \
      io.modelcontextprotocol.server.name="io.github.data-director-agent/${MEMBER}"

RUN useradd --system --uid 10001 --user-group --home-dir /nonexistent --no-create-home mcp
COPY --from=build /opt/mcp /opt/mcp

ENV PATH=/opt/mcp/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER mcp
ENTRYPOINT ["mcp-server", "stdio"]
