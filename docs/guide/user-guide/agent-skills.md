# Agent Skills

An **Agent Skill** is a folder of written instructions that teaches an AI agent how to do one task
well, such as helping someone choose a licence for a dataset. Data Director's Skills are kept in
their own repository, [`data-director-agent/skills`](https://github.com/data-director-agent/skills),
so that you can use them in an AI tool you already have, without the Data Director app.

Skills use an [open format](https://agentskills.io) that many AI tools read. The repository also
sets up Data Director's **MCP servers**: small programs that let an agent look something up, such as
a DOI or a licence, rather than rely on what its model remembers.

## Skills

| Skill | What it helps with |
|---|---|
| `deposit-check` | Checking a folder of data before you deposit or share it: what to fix, what you need to decide, and what was not checked. It changes none of your files |
| `licence-choice` | Choosing a licence for a research dataset: what your funder, journal or institution requires, who holds the rights, and what reuse you want to allow. You make the choice |

## MCP servers

None of these needs an account or a key to start.

| Server | What it does |
|---|---|
| [`spdx`](../../../mcp-spdx/README.md) | Looks up a licence in the SPDX licence list |
| [`subjects`](../../../mcp-subjects/README.md) | Lists fields of research from two classifications (ANZSRC and OECD) |
| [`doaj`](../../../mcp-doaj/README.md) | Reads an open access journal's licence and deposit terms |
| [`fairsharing`](../../../mcp-fairsharing/README.md) | Reads a FAIRsharing record about a standard, database or policy. Searching needs a FAIRsharing account |
| [`datacite`, `orcid`, `ror`](../../../mcp-pid/README.md) | Look up a DataCite DOI, an ORCID iD, or a research organisation |
| [`artefact-checks`](../../../mcp-artefact-checks/README.md) | Checks a published dataset, or a folder on your computer, for the basics of reuse. The folder is not uploaded |

## Installing them

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Git](https://git-scm.com/downloads) first. uv downloads and runs the servers, so the first start is
slower. Then follow the steps for your tool:

=== "Claude Code"

    ```sh
    claude plugin marketplace add data-director-agent/skills
    claude plugin install data-director@data-director
    ```

=== "Codex"

    ```sh
    codex plugin marketplace add data-director-agent/skills
    codex plugin add data-director@data-director
    ```

=== "Antigravity"

    ```sh
    agy plugin install https://github.com/data-director-agent/skills
    ```

    This follows Antigravity's documentation and has not been tested.

=== "OpenCode"

    ```sh
    npx skills add data-director-agent/skills -g -a opencode
    ```

    This installs the Skills. For the servers, copy the ones you want from
    `opencode/opencode.json` in the repository into your own `opencode.json`.

The repository's README covers other tools, and lists the versions each one was tested with.

Then ask your question as you normally would, for example "Which licence should I put on my survey
data?". Your tool decides when a Skill applies.

## How this differs from the app

- **The app's checks do not apply.** Data Director checks its agents' answers against their sources
  and keeps a [record](records.md) of each run. Your own tool does neither, so check what it tells
  you.
- **Your data go where your tool sends them.** What you type, what a server returns and any files
  your tool opens may reach the AI model it uses. Check that your institution allows this before you
  use it with personal or sensitive data.
- **It is not legal advice**, here or in the app. Ask your research data or contracts team about
  ownership and legal questions.

## Writing a Skill, or using one in an agent

To suggest a Skill or a correction, open an issue in the
[`skills` repository](https://github.com/data-director-agent/skills/issues). If you write a Data
Director agent, it can load the same Skills: a released copy is kept in the agent's package and
pinned, as [Tools: MCP servers and Agent Skills](../../specs/agents.md#tools-mcp-servers-and-agent-skills)
sets out. None of the agents loads one yet.
