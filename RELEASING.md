# Releasing

How versions are chosen, how a release is made and what a release does and does not change. The
commit and pull request conventions that drive it are in [CONTRIBUTING.md](CONTRIBUTING.md).

## What is published where

Which channel each kind of asset uses, what is public at alpha and the bar an asset meets before
it is first published are decided in [Publishing](docs/specs/system.md#publishing). Where each
stands today:

| Asset | Channel | Status |
|---|---|---|
| `inventory` | PyPI and TestPyPI | Published ([below](#publishing-to-pypi-and-testpypi)) |
| `sdk`, `harness` | TestPyPI | Published ([below](#publishing-to-pypi-and-testpypi)) |
| App and in-tree agents | GHCR container image | Published ([below](#publishing-the-container-image)) |
| Contract-free libraries, and `mcp-pid` | PyPI and TestPyPI | From their next release ([below](#publishing-to-pypi-and-testpypi), #1627) |
| MCP servers | PyPI and TestPyPI, an image on GHCR, and the MCP Registry | From each one's next release ([below](#publishing-the-mcp-servers)) |
| Agents, app, workbench, admin, brokers as wheels | The SDK's index (TestPyPI) | Not yet (#110) |
| Agent Skills | The `skills` repository and its plugin marketplace | Not yet (#1628) |
| `@data-director/agent-view`, `@data-director/inventory` | npm | Not yet (#1629) |
| Contract schemas and trace conventions | w3id URIs with the documentation site | Not yet (#1219) |

Each issue adds its channel's job and set-up steps to this page when it lands.

## How it works

[release-please](https://github.com/googleapis/release-please) does the work; nobody edits a
version or a changelog by hand. `.github/workflows/release.yaml` runs on every push to
`main`. Its configuration is `release-please-config.json`, and `.release-please-manifest.json`
records the last released version of each package.

- Each package is versioned on its own: `sdk`, `harness`, `workbench`, `app` and each agent in
  `agents/`. Its component name is in the configuration (`agent-orchestrator-stub`, `sdk`, …).
- The [Conventional Commit](https://www.conventionalcommits.org/) subjects of the squash-merged
  pull requests (the only merge the repository allows; see
  [Merging a pull request](CONTRIBUTING.md#merging-a-pull-request)) that touch a package's directory decide its next version. A commit that touches
  only the package's tests does not.
- release-please keeps **one** release pull request open for every package with a pending release,
  titled `chore(main): release main`, and rewrites it after every merge to `main`. It changes each
  package's `pyproject.toml` (and `app/web/package.json`), `CHANGELOG.md` and the manifest.
- The workflow also refreshes `uv.lock` on the release branch, because release-please cannot.
- Because the release pull request only bumps versions, CI, Accessibility and CodeQL skip the jobs
  that test code for it (`scripts/ci_changes.sh --release`), and the image build is skipped. Any
  other change on its branch runs them, and the merge queue runs every job before it merges.
- Nothing is tagged or published until the release pull request is merged. Merging it tags each
  package `<component>-v<version>` (for example `harness-v0.2.0-alpha`) and creates a GitHub
  release, marked as a pre-release.
- If the merge released a package that names a package index in its `pyproject.toml`, the
  workflow then builds it and publishes it there, then installs it from the index to check it
  (see [Publishing to PyPI and TestPyPI](#publishing-to-pypi-and-testpypi)).
- If the merge released `app`, the workflow publishes the container image, tagged with the app's
  version (see [Publishing the container image](#publishing-the-container-image)).
- If the merge released an MCP server, the workflow also publishes its image and lists it in the
  MCP Registry (see [Publishing the MCP servers](#publishing-the-mcp-servers)).

## Publishing to PyPI and TestPyPI

A member is published to a package index when its `pyproject.toml` names it:

```toml
[tool.data-director]
publish = ["testpypi", "pypi"]
```

`scripts/publishing.py` reads that table, so adding a member is a change to its own
`pyproject.toml`, not to the workflow. Today:

| Index | Members |
|---|---|
| PyPI and TestPyPI | `inventory`; the contract-free libraries `units`, `subjects`, `formats`, `format-id`, `format-sustainability`, `duo`, `journals`, `dmp-template`, `metadata-records`, `registry-cache`, `artefact-checks`, `artefact-fetch`, `availability-statements`, `reuse-survey`; and `mcp-pid`, which `reuse-survey` requires |
| TestPyPI only | `sdk`, `harness` |

When a release includes one of them, `release.yaml` does this, from the commit the release was
tagged on:

1. `choose-packages` lists the released members and the indexes each names.
2. `publish-testpypi` and `publish-pypi` build each one with `uv build`, check it with
   `twine check --strict`, and upload it with `pypa/gh-action-pypi-publish`. Both use trusted
   publishing (each index trusts `release.yaml` in an environment of the same name), so no token
   is stored. Each upload carries a PEP 740 attestation of its build, signed by the same
   workflow. A version already on the index is skipped, so running the workflow again is safe.
3. `verify-published` installs each package from its index into a clean environment, imports it
   and runs its command with `--help`.

Packages are uploaded side by side, so a package and the members it requires can be released
together. `python3 scripts/publishing.py check`, run in CI and as a pre-commit hook, keeps every
published member at the bar in [Publishing](docs/specs/system.md#the-bar-for-publishing): a README
and a licence, its own release-please component, every first-party requirement bounded, and each
requirement published to the same indexes.

From TestPyPI, a package installs with:

```sh
pip install --pre --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ data-director-sdk
```

A PyPI release cannot be replaced, only yanked, and its name cannot be reused. The sdk and harness
stay on TestPyPI; publishing them to PyPI is a separate decision, after the contract reaches 1.0
or sooner (TODO(#260)).

### Set-up

Once, by a maintainer, in this repository's settings:

1. Create the environment `testpypi`, limited to the `main` branch.
2. Create the environment `pypi`, limited to the `main` branch, with a required reviewer, so that
   a release is published only when a maintainer approves it.

Then for every member that names an index, before its first release there, reserve its name and
register its publisher. `python3 scripts/publishing.py names` lists every published member (with
`_` for `-`).

PyPI and TestPyPI allow one *pending* publisher per combination of owner, repository, workflow and
environment, and every package here shares all four, so only one name could be registered that way.
Create each project first instead, because the limit does not apply to an existing project:

1. On the index, create a short-lived API token (for a name not yet there, scoped to the whole
   account), and export it as `TWINE_PASSWORD` with `TWINE_USERNAME=__token__`.
2. Upload a placeholder, which reserves the name. Use a version below any release-please will
   make, since an index never accepts a version twice:

   ```sh
   name=data-director-units   # the distribution name
   d=$(mktemp -d) && mkdir -p "$d/src/${name//-/_}" && touch "$d/src/${name//-/_}/__init__.py"
   printf '# %s\n\nPlaceholder that reserves the name; see https://github.com/data-director-agent/data-director.\n' "$name" > "$d/README.md"
   printf '[project]\nname = "%s"\nversion = "0.0.0.dev0"\nreadme = "README.md"\n[build-system]\nrequires = ["uv_build"]\nbuild-backend = "uv_build"\n' "$name" > "$d/pyproject.toml"
   uv build "$d" --out-dir "$d.dist" && uvx twine upload --repository testpypi "$d".dist/*   # or --repository pypi
   ```

3. In the new project's *Publishing* settings, add a trusted publisher: owner
   `data-director-agent`, repository `data-director`, workflow `release.yaml` and the environment
   named after the index.
4. Delete the token.

Never reserve a name on PyPI that the member's `publish` table does not list for it.

## Publishing the MCP servers

Each MCP server (`mcp-*`) is published to both indexes and also says `mcp-registry = true`:

```toml
[tool.data-director]
publish = ["testpypi", "pypi"]
mcp-registry = true
```

Beside its `pyproject.toml` is `server.json`, its entry in the
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.data-director-agent/<path>`,
which `scripts/publishing.py check` keeps in step with the package (`scripts/mcp_registry.py`).
release-please updates its versions (`extra-files` in `release-please-config.json`). When a
release includes a server, besides the [index jobs](#publishing-to-pypi-and-testpypi):

1. `mcp-images` calls `.github/workflows/mcp-images.yml`, which builds
   `ghcr.io/data-director-agent/<path>` from `docker/mcp.Dockerfile` for `linux/amd64` and
   `linux/arm64`, starts each over stdio and checks it lists its tools
   (`scripts/smoke_mcp_stdio.py`), pushes them with an SBOM and provenance, tags them with the
   server's version and `sha-<short>`, and attests the build provenance. There is no `edge` or
   `latest`: an image follows the server's releases. A pull request that touches a server builds
   and checks every server's image, and publishes nothing.
2. `publish-mcp-registry`, once the package is on PyPI and checked (`verify-published`) and the
   image is on GHCR, starts the published package as a client would
   (`uvx data-director-<path>==<version> stdio`), downloads `mcp-publisher` at a pinned version
   and checksum, logs in with the workflow's OIDC token (`mcp-publisher login github-oidc`) and
   publishes the entry that `publishing.py server-json <path> --image <image>` writes: the
   committed one, with the image beside the PyPI package.

The registry checks that the PyPI release's README says
`mcp-name: io.github.data-director-agent/<path>` and that the image carries the label
`io.modelcontextprotocol.server.name` with that name, so both must say it before the release. A
version is listed once and never replaced: running the job again for a listed version fails, and
a corrected entry needs a new release.

To check an image:

```sh
gh attestation verify oci://ghcr.io/data-director-agent/mcp-spdx:<version> --repo data-director-agent/data-director
```

### Adding an MCP server

1. Give it a `stdio` command and a console script named after its distribution, as the others
   have.
2. Copy a `server.json` from another server and change its name, title, description (at most 100
   characters), package and settings; add the `mcp-name:` line to its README.
3. Give it a release-please component with the two `server.json` `extra-files`.
4. Add the configuration above and run `python3 scripts/publishing.py check`.
5. Do the set-up below.

### Set-up for the MCP servers

Once, by a maintainer:

1. For each server, the TestPyPI and PyPI trusted publishers in [Set-up](#set-up).
2. In this repository's settings, create the environment `mcp-registry`, limited to the `main`
   branch. Its approval gate is the `pypi` environment's, which the job waits for.
3. Nothing is set up on the MCP Registry: it grants the `io.github.data-director-agent` namespace
   to a GitHub Actions OIDC token from a repository of that organisation.
4. After each server's first image is pushed, make its
   [package](https://github.com/orgs/data-director-agent/packages) public and check that it is
   linked to this repository.

## Publishing the container image

`.github/workflows/images.yml` builds `ghcr.io/data-director-agent/data-director` (the app and
every in-tree agent, from `docker/release.Dockerfile`) for `linux/amd64` and `linux/arm64`, and
smoke-tests each platform before anything is pushed. A push to `main` publishes it as `edge`;
the `images` job of `release.yaml` calls the same workflow when a release includes the app, and
tags it with the app's version. One image serves every package, so its tag follows the app's
version, and every package's version is in its `org.data-director.package-versions` label. It is
pushed with `GITHUB_TOKEN` and needs no secret. [Container images](deploy/README.md#container-images)
says how to run it.

Set-up, once, by a maintainer: after the first push, make the
[package](https://github.com/orgs/data-director-agent/packages/container/package/data-director)
public, and check that it is linked to this repository.

## Version numbers

Every package stays on `0.x` alpha pre-releases (`0.2.0-alpha`, `0.2.0-alpha.1`, …) until the
contract and its schemas are stable. uv reads these as `0.2.0a0`, `0.2.0a1`.

- A breaking change raises the minor version, not the major one; a feature or fix raises the
  alpha number.
- Moving any package to 1.0 is a deliberate decision, made by changing
  `release-please-config.json` in its own pull request, not by a commit's type.

TODO(#260): define the criteria for 1.0.

## Versions packages require of each other

Inside the workspace, uv resolves `data-director-sdk` and the other members to their own
directories and ignores any version. A built wheel keeps the requirement as written, so each
member names a lower bound for every member it needs at run time (`data-director-sdk>=0.2.0a0`).
A published member also caps it at the next version that may break it:
`data-director-registry-cache>=0.1.0a0,<0.2`. Before 1.0 a breaking change raises the minor
version, so the cap is the next minor; from 1.0, the next major.

- The lower bound is the oldest release the package works with. Raise it in the same pull request
  as a change that uses something newer. A release does not move it.
- The cap moves with releases. When release-please raises a member to the version a cap names
  (`registry-cache` to `0.2.0-alpha.0`), the `refresh-lock` job runs
  `python3 scripts/publishing.py bound` on the release branch, which raises that cap in every
  member that requires it (`<0.3`), and then refreshes `uv.lock`. The workspace already tested
  each dependant against the new version in the pull request that made the breaking change, and
  a moved cap is not a version-only change, so CI tests the release pull request's code again.
  A dependant's moved cap reaches its index with its own next release.
- `python3 scripts/publishing.py check` rejects a published member whose first-party requirement
  lacks a lower bound or the cap it should have. TODO(#276): the members that are not yet
  published do not all have bounds.

## Making a release

Merge the release pull request at a milestone, such as a deployment or a hand-over to testers, not
after every feature.

1. Open the release pull request and read what it holds: the packages, their new versions and the
   changelog entries. A wrong entry is fixed with a commit override (see
   below), not by editing the release pull request.
2. Wait for CI, including the lock-file refresh, to pass.
3. Merge it. Confirm that the tags and GitHub releases exist.

The deployment follows `main` (`deploy/deploy.sh`), not tags, so a release does not change what is
deployed.

## Archiving in Zenodo

Each merged release pull request is also archived in [Zenodo](https://zenodo.org/), so that the
software has a DOI. The repository has one Zenodo record. Its concept DOI always resolves to the
latest version and is the one to cite in general; each release publishes a new version with a DOI
of its own.

- `release.yaml` calls `.github/workflows/zenodo.yml` when merging the release pull request
  creates at least one release. One merge makes one version, however many packages it released.
- `zenodo.yml` zips the merge commit with `git archive` and runs `scripts/zenodo.py release`, which
  makes a new version, replaces its file with the zip and publishes it. The merge commit is the one
  release-please tagged the releases on (the `release_sha` output of `release.yaml`), which is not
  always the commit that started the run: when two pushes land on `main` together, the run for the
  earlier one can create the releases.
- The record's metadata comes from `CITATION.cff`: title, abstract, authors, keywords, licence and
  references. The description also records the commit and every package's version from
  `.release-please-manifest.json`. Correct the metadata there, not in Zenodo, since the next
  release overwrites it.
- Keep Zenodo's own GitHub integration switched off for this repository. It archives every GitHub
  release, and release-please makes one for each package, so it would duplicate versions.
- If the job fails, run **Zenodo** from the Actions tab with the release commit as `ref`. It
  carries on with a draft the failed run left; once a version is published, running it again
  publishes another, so check Zenodo first.
- If the job says `ZENODO_TOKEN is not set`, the secret is missing from the `zenodo` environment
  (Settings, Environments, zenodo). Add it there and run **Zenodo** again. If Zenodo answers
  `403 Permission denied` (or 401), it does not accept the token: make a new one, with the scopes
  `deposit:write` and `deposit:actions`, from the Zenodo account that owns the record, and replace
  the secret.

`uv run scripts/zenodo.py release --archive <zip> --dry-run` prints the metadata without calling
Zenodo.

### Setting it up

This is done once, by a Zenodo account holder who will own the record.

1. In Zenodo, under Applications, create a personal access token with the scopes `deposit:write`
   and `deposit:actions`.
2. Create the draft record and reserve its DOI. Nothing is public yet.

   ```sh
   ZENODO_TOKEN=<token> uv run scripts/zenodo.py create
   ```

   To rehearse first, make a token on [Zenodo Sandbox](https://sandbox.zenodo.org/) and set
   `ZENODO_API=https://sandbox.zenodo.org/api` for `create` and `release`.

3. In the repository's settings, create an environment named `zenodo` with the secret
   `ZENODO_TOKEN` and the variable `ZENODO_RECORD_ID` set to the record ID that `create` printed.
   Restrict the environment to the `main` branch.
4. Add the concept DOI that `create` printed to `CITATION.cff` as `doi:` in a pull request.
5. To publish the first version without waiting for a release, run **Zenodo** from the Actions tab.

Until `ZENODO_RECORD_ID` is set, `zenodo.yml` does nothing.

## When something is wrong

- **A tag is missing.** release-please counts commits from the tag `<component>-v<version>` that
  matches the version in `.release-please-manifest.json`, so every version in the manifest must
  have its tag. Push the missing tag, then run `release-please` from the Actions tab
  (`workflow_dispatch`) to rebuild the release pull request.
- **A commit is wrongly classified.** Edit the description of the merged pull request that produced
  it to add a `BEGIN_COMMIT_OVERRIDE` block giving the intended subject, then run the workflow
  again. See release-please's documentation for the format.
- **A version needs setting directly.** Add a `Release-As: x.y.z` trailer to a commit that touches
  the package.
- **Every run fails with `Failed to find file: release-notes.md`.** When the release pull request's
  notes outgrow GitHub's limit on a description, release-please keeps them in `release-notes.md` on
  the branch `release-please--branches--main--release-notes` and links to that file. If the file
  is lost, every later run fails (#1705). Close the release pull request (nothing is tagged until
  it is merged), delete that branch, then run `release-please` again (`gh workflow run
  release.yaml`) to open a new one. To keep the notes short, the changelogs leave out `build`,
  `ci`, `chore`, `test`, `refactor` and `style` commits (`changelog-sections` in
  `release-please-config.json`).

## Keeping this page current

Change this page in the same pull request as any change to `release-please-config.json`,
`.release-please-manifest.json`, `.github/workflows/release.yaml`,
`.github/workflows/zenodo.yml` or `scripts/zenodo.py`, and in the same pull request as a change
to what is published or where.
