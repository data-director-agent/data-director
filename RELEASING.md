# Releasing

How versions are chosen, how a release is made and what a release does and does not change. The
commit and pull request conventions that drive it are in [CONTRIBUTING.md](CONTRIBUTING.md).

## What is published where

Which channel each kind of asset uses, what is public at alpha and the bar an asset meets before
it is first published are decided in [Publishing](docs/specs/system.md#publishing). Where each
stands today:

| Asset | Channel | Status |
|---|---|---|
| `inventory` | PyPI and TestPyPI | Published ([below](#publishing-to-testpypi-and-pypi)) |
| `sdk`, `harness` | TestPyPI | Published ([below](#publishing-to-testpypi-and-pypi)) |
| App and in-tree agents | GHCR container image | Published ([below](#publishing-the-container-image)) |
| Contract-free libraries | PyPI and TestPyPI | From each one's next release ([below](#publishing-to-testpypi-and-pypi)) |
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
- If the merge released a package that names an index in its `pyproject.toml`, the workflow then
  builds that package and publishes it there: to [TestPyPI](https://test.pypi.org/), then, if it
  names PyPI as well, to [PyPI](https://pypi.org/) (see below).
- If the merge released `app`, the workflow publishes the container image, tagged with the app's
  version (see [Publishing the container image](#publishing-the-container-image)).
- If the merge released an MCP server, the workflow also publishes its image and lists it in the
  MCP Registry (see [Publishing the MCP servers](#publishing-the-mcp-servers)).

## Publishing to TestPyPI and PyPI

A Python member is published to a package index only if its own `pyproject.toml` names it:

```toml
[tool.data-director.publish]
channels = ["testpypi", "pypi"]
```

| Members | Channels | Why |
|---|---|---|
| `sdk`, `harness` | `testpypi` | An agent in another repository needs the SDK, and the harness's test kit, from an index (ADR-0031); PyPI waits for the 1.0 criteria (TODO(#260)). |
| `inventory` and the contract-free libraries | `testpypi`, `pypi` | A researcher runs `uvx data-director-inventory path/to/dataset` without a checkout (#552); other projects install the libraries by name (#1627). |

`scripts/publishing.py check` (CI, Architecture) holds every member that names an index to the bar
in [Publishing](docs/specs/system.md#the-bar-for-publishing): README and licence, its own
release-please component, and only first-party requirements published to the same index. `pypi`
needs `testpypi`, so every build is rehearsed there first.

When the release pull request is merged, `release.yaml` reads the channels of each released
package at the release commit (`publishing.py targets`) and, for each package:

1. `publish-testpypi` builds it, runs `twine check --strict`, attests the build provenance of the
   wheel and sdist, uploads them, then installs the published version from TestPyPI in a clean
   environment, with third-party requirements from PyPI, and imports it
   (`scripts/check_wheels.py --index-url`).
2. If it names PyPI and every TestPyPI job passed, `publish-pypi` does the same with PyPI, once a
   maintainer approves the `pypi` environment.

Both use trusted publishing: each index trusts `.github/workflows/release.yaml` running in its
environment, and no token is stored. A version already on the index is skipped, so running the
workflow again is safe. To check a downloaded file's attestation:

```sh
gh attestation verify data_director_units-0.1.0a1-py3-none-any.whl --repo data-director-agent/data-director
```

To install from TestPyPI:

```sh
pip install --pre --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ data-director-sdk
```

A PyPI release cannot be replaced, only yanked, and its name cannot be reused. The first upload is
what reserves a name: a pending trusted publisher does not.

### Adding a package

1. Give it a release-please component (`release-please-config.json`, and its version in
   `.release-please-manifest.json`).
2. Add `[tool.data-director.publish]` to its `pyproject.toml` and run
   `uv run --no-project --python 3.14 scripts/publishing.py check`.
3. Have a maintainer do the set-up below for its distribution name before the release pull request
   that first includes it is merged.

### Set-up, once per package, by a maintainer

1. On TestPyPI, add a pending trusted publisher for the distribution (`data-director-<name>`):
   owner `data-director-agent`, repository `data-director`, workflow `release.yaml`, environment
   `testpypi`.
2. If it names PyPI, do the same on PyPI with environment `pypi`.

And once for the repository: create the environments `testpypi` and `pypi`, each limited to the
`main` branch, and give `pypi` a required reviewer so that nothing reaches PyPI until a maintainer
approves it.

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

## Publishing the MCP servers

Each MCP server (`mcp-*`) names every channel:

```toml
[tool.data-director.publish]
channels = ["testpypi", "pypi", "ghcr", "mcp-registry"]
```

Beside its `pyproject.toml` is `server.json`, its entry in the
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.data-director-agent/<path>`,
which `scripts/publishing.py check` keeps in step with the package (`scripts/mcp_registry.py`).
release-please updates its versions (`extra-files` in `release-please-config.json`). When a
release includes a server, after the [TestPyPI and PyPI jobs](#publishing-to-testpypi-and-pypi):

1. `mcp-images` calls `.github/workflows/mcp-images.yml`, which builds
   `ghcr.io/data-director-agent/<path>` from `docker/mcp.Dockerfile` for `linux/amd64` and
   `linux/arm64`, starts each over stdio and checks it lists its tools
   (`scripts/smoke_mcp_stdio.py`), pushes them with an SBOM and provenance, tags them with the
   server's version and `sha-<short>`, and attests the build provenance. There is no `edge` or
   `latest`: an image follows the server's releases. A pull request that touches a server builds
   and checks every server's image, and publishes nothing.
2. `publish-mcp-registry`, once the package is on PyPI and the image on GHCR, starts the published
   package as a client would (`uvx data-director-<path>==<version> stdio`), downloads
   `mcp-publisher` at a pinned version and checksum, logs in with the workflow's OIDC token
   (`mcp-publisher login github-oidc`) and publishes the entry that
   `publishing.py server-json <path> --image <image>` writes: the committed one, with the image
   beside the PyPI package.

The registry checks that the PyPI release's README says `mcp-name: io.github.data-director-agent/<path>`
and that the image carries the label `io.modelcontextprotocol.server.name` with that name, so the
README and the image must say it before the release. A version is listed once and never replaced:
running the job again for a listed version fails, and a corrected entry needs a new release.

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
4. Add the four channels and run `uv run --no-project --python 3.14 scripts/publishing.py check`.
5. Do the set-up below, and that in [Adding a package](#adding-a-package).

### Set-up, once, by a maintainer

1. For each server, the TestPyPI and PyPI trusted publishers in
   [Set-up, once per package](#set-up-once-per-package-by-a-maintainer).
2. In this repository's settings, create the environment `mcp-registry`, limited to the `main`
   branch. Its approval gate is the `pypi` environment's, which the job waits for.
3. Nothing is set up on the MCP Registry: it grants the `io.github.data-director-agent`
   namespace to a GitHub Actions OIDC token from a repository of that organisation.
4. After each server's first image is pushed, make its
   [package](https://github.com/orgs/data-director-agent/packages) public and check that it is
   linked to this repository.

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
member names a lower bound for every member it needs at run time (`data-director-sdk>=0.2.0a0`);
`scripts/check_boundaries.py` rejects one without a version ([System and boundaries](docs/specs/system.md)).

- The lower bound is the oldest release the package works with. Raise it in the same pull request
  as a change that uses something newer. A release does not move it.
- There is no upper bound yet. release-please raises a minor version for a breaking change, and an
  upper bound such as `<0.3` would stop `uv lock` resolving in the release pull request until
  someone edited it. TODO(#276): decide how upper bounds move with releases before any package is
  published.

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

## Keeping this page current

Change this page in the same pull request as any change to `release-please-config.json`,
`.release-please-manifest.json`, `.github/workflows/release.yaml`,
`.github/workflows/zenodo.yml` or `scripts/zenodo.py`, and in the same pull request as a change
to what is published or where.
