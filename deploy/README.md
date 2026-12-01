# Deploying to a VM

This directory sets up one Ubuntu VM to run the Data Director app (`app/`) and its agents, and to
keep it deployed: every five minutes the VM fetches `main`, and builds and serves the newest
commit on it that CI passed. A commit that fails to start is rolled back. The VM pulls; GitHub never
connects to it, so it needs no inbound access but HTTP(S) and no deploy key.

```text
 GitHub ── push to main ──▶ CI ──▶ "CI passed" check on the commit
   ▲                                          │
   │ git fetch, checks API (every 5 min)      │
   │                                          ▼
 VM: data-director-deploy.timer ──▶ deploy.sh ── build ──▶ /opt/data-director/releases/<sha>
                                              └─ switch /opt/data-director/current, restart
 browser ──HTTPS──▶ NGINX ──▶ app (ORCID sign-in) 127.0.0.1:7860 ──▶ agents 127.0.0.1:8101–8117
 admin ──HTTPS :8443──▶ NGINX ──▶ workbench (ORCID, admins only) 127.0.0.1:8000 ──┘
 operator ──SSH tunnel──▶ admin service (read-only, no NGINX) 127.0.0.1:8200
```

The app signs people in with ORCID, and each run acts for the person who signed in
([Policy and identity](../docs/specs/policy-and-identity.md)). NGINX adds no password of its own; the app answers 401 to
a request without a session. The app and agents listen on loopback only ([Agents](../docs/specs/agents.md)). Keep
it that way: a request that reaches an agent directly carries no sign-in.

The [workbench](#the-workbench) runs beside the app as a service of its own, on port 8443, for
admins only. The [admin service](#the-admin-service), a read-only view of the deployment, listens
on loopback alone and is reached through an SSH tunnel.

## What is here

| File | What it does |
|---|---|
| `/usr/local/bin/data-director` | Installed by `install.sh`: `scripts/dd.py`, run from the clone, never from a release. `sudo data-director edit` changes `/etc/data-director/deployment.yaml`, checked before it is saved, and `apply` makes the instance what it says; `doctor` checks the deployment; `secret …` is `secret.sh`. See "Changing the deployment" and "Day to day", and the [command reference](../docs/guide/operations/commands.md). |
| `secret.sh` | As root, gives an agent a secret such as its model key (`set`), takes it away (`remove`) or lists them (`list`); see "Secrets" below. |
| `broker-credentials.sh` | As root, gives each agent named (by default, every deployed agent) a model broker credential (through `secret.sh`) and writes the broker's `agent-credentials` list of their digests; see [The model broker](../docs/guide/operations/model-broker.md#on-a-vm). |
| `credentials.sh` | Turns the files in `/etc/data-director/credentials/<agent>/` into that agent's credentials drop-in. `install.sh` and `secret.sh` use it. |
| `install.sh` | Run once as root: packages, Node 22, uv, the `datadirector` user, directories, units, NGINX site (in place of the packaged default site), first deployment. Run again to install changed units or NGINX config. With `--gateway`, also runs the [LiteLLM gateway](#the-litellm-gateway). |
| `deploy.sh` | One pass of the deployment (fetch, check CI, build, switch, check health, roll back). |
| `restart.sh` | Restarts the target's units, the agents a few at a time and the app last. `install.sh` installs it to `/usr/local/lib/data-director/`; `data-director-restart.service` runs it as root. |
| `deploy.env.example` | `deploy.sh`'s settings: repository, branch, check name, releases kept, when a build or a switch waits. |
| `systemd/data-director.target` | The app and the agents, started and restarted together. It names no agent: `apply` writes which agents it starts. |
| `systemd/data-director-app.service` | The app (`data-director`), on 127.0.0.1:7860. |
| `systemd/data-director-workbench.service` | The workbench (`workbench serve`), on 127.0.0.1:8000, for admins only. Part of the target once `install.sh` enables it. |
| `systemd/data-director-admin.service` | The admin service (`dd-admin serve`), on 127.0.0.1:8200 only, read-only. Part of the target; `install.sh` enables it. |
| `systemd/data-director-model-broker.service` | The model broker (`dd-model-broker serve`), on 127.0.0.1:8300, as its own user `data-director-broker`. Installed but not enabled ([The model broker](#the-model-broker)). |
| `systemd/data-director-deposit-broker.service` | The deposit broker (`dd-deposit-broker serve`), on 127.0.0.1:8310, as its own user `data-director-deposit-broker`. Installed but not enabled ([The deposit broker](../docs/guide/operations/deposit-broker.md)). |
| `systemd/data-director-llm-gateway.service` | The [LiteLLM gateway](#the-litellm-gateway) and its database, in Docker, on 127.0.0.1:4000. Installed by `install.sh`, enabled only with `--gateway`; not part of the target. |
| `llm-gateway/` | The LiteLLM gateway: its compose file, models, admin script and tests ([its README](llm-gateway/README.md)). |
| `systemd/data-director-agent@.service` | One agent per instance, named as in `app/config/agents.yaml` (`@example-hello`, `@advisor-quality`, …): each agent `deployment.yaml` runs. |
| `systemd/data-director-deploy.{service,timer}` | Runs `deploy.sh` every five minutes. |
| `systemd/data-director-restart.{path,service}` | Restart `data-director.target`'s units (`restart.sh`), as root, when `deploy.sh` writes `/opt/data-director/restart-requested`. The deploy user has no sudo rule. |
| `agents/<name>.env` | Each agent's port, which must match `app/config/agents.yaml`. |
| `../scripts/check_systemd.sh` | Lints the units with `systemd-analyze verify` and systemdlint; run it before changing one. CI runs it. |
| `systemd-lint-baseline.txt` | The systemdlint findings accepted, each with its reason. A new finding fails the check; so does a line that no longer matches one. |
| `backup.sh`, `restore.sh`, `stores.sh`, `gateway-store.sh` | Back up the settings, secrets and stores, and put them back on a clean VM; `stores.sh` finds where each store is kept, and `gateway-store.sh` dumps and restores the LiteLLM gateway's database. See [Backups](#backups). |
| `backup.env.example` | `backup.sh`'s settings: where backups go and how many days they are kept. |
| `systemd/data-director-backup.{service,timer}` | Runs `backup.sh`, as root, every night. |
| `systemd/data-director-escalations.{service,timer}` | Runs `dd-harness escalations sweep`, as the app's user, every hour: an escalation nobody has taken within the profile's `stewardship.reroute_after` is sent to its team again ([Data stewards](../docs/specs/stewardship.md), invariant 13). |
| `wait-for-ports.sh` | Holds the app back until the agents answer, since it reads their cards once at start-up. |
| `nginx/data-director.conf` | The reverse proxy: HTTPS only, long timeouts for runs, `/a2a`, `/mcp` and `/server-status` closed from outside; the app on 443, the workbench on 8443. |

Every agent, the standards advisor included, is a service of its own; the app runs none in its
process ([The app](../docs/specs/app.md)).

## Layout on the VM

| Path | Holds |
|---|---|
| `/opt/data-director/repo.git` | A bare clone of the branch. |
| `/opt/data-director/releases/<sha>/` | One built commit each: source, `.venv`, the re3data registry, `app/web/dist` with the browser scanner's bundle in `app/web/dist/inventory-bundle/`, and `REVISION`, the full commit hash the app reports as its build. The newest three are kept. |
| `/opt/data-director/current` | Link to the live release. The units run from it. |
| `/opt/data-director/cache/sources/` | What agents' built sources are built from (`dd-sources prepare`), one subdirectory per source, such as the pinned re3data export: downloaded once per pin and shared by releases. |
| `/opt/data-director/cache/inventory-wheels/` | The wheels the browser scanner's bundle holds (`npm run bundle` in `inventory/browser`): Pyodide's builds from `cdn.jsdelivr.net` and the rest from PyPI, each checked against its lock. Downloaded once per pin and shared by releases. |
| `/opt/data-director/failed-commits` | Commits that did not start. They are not tried again. |
| `/opt/data-director/deploy.paused` | While it exists, deployments are held back ([Holding deployments back](#holding-deployments-back)). |
| `/var/lib/data-director/runs/` | The run store (`DD_RUNS_DIR`). It outlives releases. |
| `/var/lib/data-director/projects/` | The project store (`DD_PROJECTS_DIR`): each project's log and documents. It outlives releases. |
| `/var/lib/data-director/workbench-runs/` | The workbench's run store, apart from the app's. |
| `/var/lib/data-director/app-sessions/`, `workbench-sessions/` | Who is signed in to the app and to the workbench (`DD_SESSIONS_FILE`), so that a restart signs nobody out. Readable by the service user alone, and not backed up: putting one back could revive a session since signed out. |
| `/opt/data-director/python/` | The Python interpreters uv installs, which each release's `.venv` links to, readable by every service's user (the model broker's included). |
| `/var/lib/data-director/` | Also the service user's home: uv's package cache, npm's cache. |
| `/var/cache/data-director-agent-<name>/` | One agent's local cache of the live registry routes it reads (`DD_REGISTRY_CACHE_DIR`), such as FAIRsharing's records. Safe to delete: `systemctl clean --what=cache data-director-agent@<name>` empties it, or `dd-registry-cache clear <file>` (with `--prefix` for some keys) after a registry corrects a record. |
| `/etc/data-director/deployment.yaml` | What this instance runs: its name, the orchestrator (`model` or `stub`), any agents disabled, and its administrators and steward teams (`config/examples/deployment.yaml`). The one file to edit for that; `apply` writes the rest. |
| `/etc/data-director/profile.yaml` | The profile, generated by `apply` from `deployment.yaml` and the release's example, and named by `DD_PROFILE` in `app.env`. Do not edit it. |
| `/etc/systemd/system/data-director.target.d/agents.conf`, `data-director-app.service.d/agents.conf` | Generated by `apply`: the agents the target starts, and the `After=` and `DD_WAIT_PORTS` that make the app wait for them. |
| `/etc/data-director/app.env` | The app's settings (`config/examples/app.env`); `DD_OIDC_*` and `DD_APP_PUBLIC_URL` are required. |
| `/etc/data-director/workbench.env` | The workbench's settings (`config/examples/workbench.env`): `DD_OIDC_*` and `DD_WORKBENCH_PUBLIC_URL`. It runs under the instance's profile, so its administrators are in `deployment.yaml`. |
| `/etc/data-director/agents.env` | Settings every agent service shares. |
| `/etc/data-director/agents/<name>.env` | One agent service's own settings (`DD_STANDARDS_*`, a model id). |
| `/etc/data-director/credentials/` | Agents' secrets (`<agent>/<secret>`, put there by `secret.sh`) and the app's (`app/`), readable by root alone. Never put a key or secret in an `.env` file. |
| `/etc/data-director/credentials/model-broker/` | The model broker's secrets, readable by root alone; systemd hands them to the broker's unit only. |
| `/etc/data-director/credentials/deposit-broker/` | The deposit broker's secrets, readable by root alone: its key-encryption key, its subject key and its OAuth applications (`{}` until one is registered). |
| `/etc/data-director/credentials/llm-gateway/` | The LiteLLM gateway's secrets, readable by root alone: its own three, which `install.sh --gateway` makes once, and the provider keys, which `secret.sh` puts there. |
| `/etc/data-director/llm-gateway.env` | The LiteLLM gateway's settings (`config/examples/llm-gateway.env`). |
| `/etc/data-director/llm-gateway.yaml` | The gateway's models, if the operator has written one; otherwise `config.yaml` as `install.sh` copied it. |
| `/etc/data-director/model-broker.env` | The model broker's settings (`config/examples/model-broker.env`). |
| `/var/lib/data-director-model-broker/` | The model broker's store of sealed keys and token counts, readable by its user alone. |
| `/etc/data-director/deposit-broker.env` | The deposit broker's settings (`config/examples/deposit-broker.env`): the repository API roots it may call, the sandbox only by default. |
| `/var/lib/data-director-deposit-broker/` | The deposit broker's store of people's sealed repository tokens, readable by its user alone. Not backed up: a person connects their account again. |
| `/etc/data-director/admin.env` | The admin service's overrides, if any (optional; [docs/guide/operations/admin.md](../docs/guide/operations/admin.md)). |
| `/etc/data-director/deploy.env` | `deploy.sh`'s settings. |
| `/etc/data-director/backup.env` | `backup.sh`'s settings (`deploy/backup.env.example`). |
| `/var/backups/data-director/<time>/` | One backup each, root's alone ([Backups](#backups)). |
| `/usr/local/lib/data-director/` | `backup.sh`, `stores.sh` and `gateway-store.sh` as `install.sh` installed them from the clone; the backup unit runs these. With `--gateway`, also `llm-gateway/`: the gateway's compose file, models and start script, which its unit runs. |
| Docker volume `data-director-llm-gateway_pgdata` | The gateway's database: its keys, budgets and spend. |
| `/var/lib/data-director/.sign-in` | Marks that the run store has started afresh for sign-in (see the upgrade below). |

## Set up the VM

You need Ubuntu 22.04 or later, sudo, a DNS name that resolves to the VM, and an ORCID public API
client (free, at <https://orcid.org/developer-tools>; use <https://sandbox.orcid.org> to try it out)
whose redirect URI is `https://<name>/api/sign-in/callback`.

1. Open the firewall to the web only. Port 80 must be reachable from the internet for Let's
   Encrypt to issue and renew the certificate; on a network where it is not, ask IT for a
   certificate and put it at `/etc/letsencrypt/live/<name>/fullchain.pem` and `privkey.pem`.

   ```bash
   sudo ufw allow OpenSSH && sudo ufw allow 'Nginx Full' && sudo ufw enable
   sudo ufw allow 8443/tcp   # the workbench, if it is to run
   ```

   A firewall in front of the VM, such as the university's, must let port 8443 through too for
   the workbench to be reached.

2. Clone the repository anywhere and run the installer. It gets the certificate with certbot
   (which asks for an email address the first time).

   ```bash
   git clone https://github.com/data-director-agent/data-director.git
   cd data-director
   sudo deploy/install.sh --domain data-director.example.ac.uk
   ```

3. It stops and lists what it still needs: the ORCID client. Uncomment and set `DD_OIDC_ISSUER`
   (`https://orcid.org`) and `DD_OIDC_CLIENT_ID` in `/etc/data-director/app.env`
   (`DD_APP_PUBLIC_URL` is already filled in), and put the client's secret in a root-only file.
   Then run it again. That builds the first release, which takes some minutes, starts everything
   and enables the timer.

   ```bash
   sudoedit /etc/data-director/app.env
   sudo install -m 0600 /dev/stdin /etc/data-director/credentials/app/orcid-client-secret   # paste, Ctrl-D
   sudo deploy/install.sh --domain data-director.example.ac.uk
   ```

   Leave `DD_PRINCIPAL_ID` and `DD_PRINCIPAL_NAME` empty: the app stops at start-up if it is given
   both a provider and an operator, and `install.sh` refuses to go on.

The site is then HTTPS only: port 80 redirects, TLS 1.3 alone is offered, and HSTS is set. A
certificate from IT needs renewing by hand. One from certbot renews itself, and a hook that
`install.sh` adds reloads NGINX when it does.

`install.sh` creates `/etc/data-director/deployment.yaml`, named after the first label of
`--domain`, with the rule-based orchestrator. To change what runs, run
`sudo data-director edit` ("Changing the deployment").

Keep the clone from step 2: `install.sh` and the `data-director` command run from it. The VM
deploys from its own bare clone.

### Why it fetches over HTTPS

The repository is public, so the VM fetches it, and reads its checks, over HTTPS with no
credential at all. Nothing on the VM can push, and there is no key to rotate or revoke. HTTPS on
port 443 also passes firewalls that block outbound SSH.

If the repository becomes private, give the VM a read-only
[deploy key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys):
generate it as `datadirector` (`sudo -u datadirector ssh-keygen -t ed25519`), add the public half
to the repository without write access, add GitHub's host key to
`/var/lib/data-director/.ssh/known_hosts`, and set `DD_DEPLOY_REPO=git@github.com:data-director-agent/data-director.git`
in `deploy.env`. The checks API then needs `GITHUB_TOKEN` too, since a deploy key does not
reach the API.

## The workbench

The workbench (`workbench/README.md`) is the development way in to the harness: it runs any agent
on any input and shows the run, its evidence and its trace. On the VM it is a service of its own,
`data-director-workbench`, reached at `https://<name>:8443/`. It shares the agents and the ORCID
client with the app, and nothing else: its own unit, settings, run store and sessions. Its viewer
is written for the root of a site, so it has a port of its own rather than a path under the app.

It admits admins only. People sign in with ORCID as they do in the app, and the workbench refuses
anyone the instance's profile does not name under `administrators`, before a session is opened. Every page and
request then needs an admin's session, and each run acts for the admin who started it. An admin
taken off the list is refused from their next request.

`install.sh` creates `/etc/data-director/workbench.env`, copies the app's `DD_OIDC_ISSUER` and
`DD_OIDC_CLIENT_ID` into it, and sets `DD_WORKBENCH_PUBLIC_URL=https://<name>:8443`. To turn the
workbench on:

1. Add a second redirect URI, `https://<name>:8443/api/sign-in/callback`, to the app's ORCID
   client (ORCID's developer tools, **Redirect URIs**).
2. List the administrators' ORCID iDs, as URLs, under `administrators` in `deployment.yaml`,
   and run the installer again, which applies it and then enables and starts the unit:

   ```bash
   sudo data-director edit      # administrators: [https://orcid.org/0000-0002-1825-0097]
   sudo deploy/install.sh --domain data-director.example.ac.uk
   ```

3. Have port 8443 opened to the VM (step 1 of [Set up the VM](#set-up-the-vm)).

To change the admins, edit the list and `sudo systemctl restart data-director-workbench`.
Restarting signs everyone out of the workbench, as it does for the app. To turn it off, empty the
list and run `install.sh` again, or `sudo systemctl disable --now data-director-workbench`.

The workbench is restarted with the app on each deployment, but `deploy.sh` checks only the app's
health: a workbench that fails to start does not roll the release back. `journalctl -u
data-director-workbench` says why.

## The admin service

The admin service (`admin/README.md`) is a read-only web view of the deployment: what the doctor
finds, the releases, each service's state and journal, the agents' cards, the settings (secret
values hidden), and every person's runs and projects. It has no sign-in, so it listens on
127.0.0.1:8200 alone and NGINX does not serve it. Reach it through an SSH tunnel:

```bash
ssh -N -L 8200:127.0.0.1:8200 you@data-director.example.ac.uk   # then open http://localhost:8200
```

[Reaching the admin interfaces over SSH](../docs/guide/operations/tunnels.md) gives an `~/.ssh/config`
entry that also reaches the LLM gateway's UI and Grafana.

`install.sh` enables it; it needs no setting. It changes nothing, and names the command for each
change. [The admin service](../docs/guide/operations/admin.md) in the operations guide says what
it reads and how.

## The model broker

The model broker (`broker/README.md`) lets a person's own AI account pay for model calls. It is
alpha and nothing calls it yet, so `install.sh` creates its user, its credentials directory and its
settings file, with `DD_BROKER_HARNESS_JWKS_URL` set to the app's published keys on its loopback
address, but does not enable it. [The model broker](../docs/guide/operations/model-broker.md)
in the operations guide says how to turn it on. Its store is backed up with the others
([Backups](#backups)). `broker-admin-credential.sh` lets the admin service read the broker's
aggregate summary ([The admin service](../docs/guide/operations/admin.md#model-broker)).

The broker runs as a user of its own, so it must be able to run the release's Python. uv installs
it in `/opt/data-director/python/`. A VM installed before that kept it in
`/var/lib/data-director`, which the broker's user cannot enter, and the broker fails with
`status=203/EXEC`. Run `install.sh` again: it rebuilds the live release's `.venv` against
`/opt/data-director/python/` and restarts the services. `sudo data-director doctor` reports an
enabled broker that cannot reach its Python.


## The deposit broker

The deposit broker (`deposit-broker/README.md`) lets a person deposit a draft in a repository
through its API, with their own account there. `install.sh` creates its user, its credentials
directory and its settings file, with the Zenodo sandbox as the only repository it may call, but
does not enable it. [The deposit broker](../docs/guide/operations/deposit-broker.md) in the
operations guide says how to turn it on. Its store is not backed up: a person whose token is lost
connects their account again.
## The LiteLLM gateway

The [LiteLLM gateway](llm-gateway/README.md) puts one endpoint in front of the model providers,
records the tokens and cost of every call, and enforces budgets. It is optional. To run it on the
VM, run `install.sh` with `--gateway`:

```bash
sudo deploy/install.sh --domain data-director.example.ac.uk --gateway
```

It installs Docker and runs the gateway and its PostgreSQL database under
`data-director-llm-gateway.service`, on 127.0.0.1:4000 only. It makes the gateway's master key,
salt key and database password once, in `/etc/data-director/credentials/llm-gateway/`. Then it
makes a gateway key for the model broker, tagged `service:model-broker` and limited to $100 per
30 days (the gateway's ceiling for a key, which `config.yaml` sets), and sends the broker's
deployment-paid calls through the gateway: it sets `DD_BROKER_DEPLOYMENT_BASE_URL` in
`model-broker.env` and writes the broker's drop-in `llm-gateway.conf`. A person's own account
never goes through the gateway.

Docker's default address pools overlap a University's Wi-Fi ranges (its first project network is
172.18.0.0/16), and a route to one on the VM stops those clients connecting. So `install.sh` writes
`/etc/docker/daemon.json` with pools in 10.127.0.0/16 when no such file exists (the University of
Sheffield's Networks team keep that block free for Docker), and the compose file pins the gateway's
network to `10.127.1.0/24`. Set `DD_GATEWAY_SUBNET` in `llm-gateway.env` to use another block. On a
VM that already has a `daemon.json`, set `bip` and `default-address-pools` in it yourself. Running
`install.sh` again removes the gateway's containers and network, keeping its database, and starts
them anew, so the gateway is down for a minute or two.

Give the gateway a provider key, which restarts it:

```bash
sudo data-director secret set llm-gateway anthropic-api-key
```

`openai-api-key` and `gemini-api-key` work the same way.

Docker runs what the compose file says as root, so the unit runs root's copy of it from the
clone, in `/usr/local/lib/data-director/llm-gateway/`, never one from a release. A deployment does
not change or restart the gateway. Running `install.sh` again does both, with or without
`--gateway` once the unit is enabled. To choose the models, copy `deploy/llm-gateway/config.yaml`
to `/etc/data-director/llm-gateway.yaml`, edit it, and restart the gateway:

```bash
sudo systemctl restart data-director-llm-gateway
```

`sudo data-director doctor` reports a broker or agent sent to a gateway on the VM that does not
answer. The nightly backup holds the gateway's settings and secrets, with the rest of
`/etc/data-director`, and, while the gateway runs, its database: the keys it issued, their
budgets and its spend ([Backups](#backups)).

## Sizing

Measured on the development VM (3.8 GiB RAM, 2 vCPUs, 2 GiB swap) during a workshop of about two
dozen people on 24 November 2026 ([#1616](https://github.com/data-director-agent/data-director/issues/1616)):

| What | Memory |
|---|---|
| The app | about 600 MB |
| The LiteLLM gateway (if used) | about 700 MB |
| Each agent (16 of them) | 60 to 110 MB, about 1.4 GB together |
| The stack's working set | about 4.2 GB (2.4 GB resident, 1.8 GB in swap) |
| A release build | up to 1.5 GB (the deploy unit's `MemoryMax`) |

That VM was too small: swap use rose from 8% to 83% in a week as services were added, and under
load the host reached a load average of about 70 with some 10,000 major page faults a second.

- **Advised: 8 GiB of RAM and 2 vCPUs**, the 4.2 GB working set plus a 1.5 GB build, the operating
  system, nginx and room for growth. `install.sh` warns below 7000 MB
  (`DD_INSTALL_MIN_MEMORY_MB`; `0` silences it).
- On less, leave the gateway and unused agents out of the deployment, deploy outside working hours
  (see "Holding deployments back"), and watch the admin overview's *Host memory* tile: it turns
  amber below 600 MB available, or half the swap used.
- The units cap what they use: each agent `MemoryHigh=256M`, `MemoryMax=384M`; the app
  `MemoryHigh=1G`, `MemoryMax=1500M`. A service past its maximum is killed and restarted alone.
  The brokers, the admin service and the gateway have no cap yet, as nothing has been measured for
  them.

## Day to day

Merging to `main` is the deployment. Within about five minutes of "CI passed" turning green on
the merge commit, the VM runs it.

Each pass walks back from the tip of `main`, newest first, to the first commit that passed CI. It
skips commits still in CI, commits that failed CI and commits that failed to start here
(`failed-commits`). So when merges come faster than CI finishes, the VM still moves forward. It
never goes back past the live commit, and looks at most `DD_DEPLOY_DEPTH` (10) commits back. Each
commit it looks at is one request to the GitHub API, which allows 60 an hour without a token; set
`GITHUB_TOKEN` in `deploy.env` if a long run of failing commits uses them up.

Start with the doctor. It changes nothing, and names the command that fixes each problem it
finds:

```bash
sudo data-director doctor
```

It checks:
- that the app runs the release `current` points at, and whether the branch's tip is waiting or
  has failed;
- the deployment timer and the restart path unit, and that the installed units match the
  release's;
- that each agent the target starts is active and answers on its port, and that no unit is left
  over from an agent since removed;
- that each agent that calls a model has its key;
- the sign-in settings and the ORCID secret, and that no key sits in a file every agent reads;
- the profile, orchestrator and unreachable agents the app reports on `/api/about`;
- that no Docker network or bridge interface has a subnet that overlaps a range campus networks use
  (172.16.0.0/12 and 192.168.0.0/16, or `campus_ranges` in `deployment.yaml`): it names the
  network and its subnet, and the fix, which is `bip` and `default-address-pools` in
  `/etc/docker/daemon.json` (and `DD_GATEWAY_SUBNET` for the gateway). A bridge whose link is down,
  such as an unused `docker0`, is a note, not a problem;
- the NGINX site;
- the stores and their backups: that the backup timer is active, that the last backup succeeded
  and the newest is under two days old, that the file systems holding `/var/lib/data-director`
  and the backups have at least 10% free (and room for another backup), and that each database a
  store names answers with this release's schema (`dd-harness storage status`).

Run without `sudo`, it checks what that user can read and says what it skipped. The commands
below are what it reads.

```bash
systemctl list-timers data-director-deploy.timer        # when it next looks
journalctl -u data-director-deploy -n 50                # what each pass did
sudo systemctl start data-director-deploy.service       # look now
journalctl -u data-director -u 'data-director-agent@*' -f   # the app and agents
journalctl -u data-director-workbench -f                # the workbench
journalctl -u data-director-admin -f                    # the admin service
journalctl -u data-director -u data-director-model-broker -o cat | grep '^{'  # security events
readlink /opt/data-director/current                     # which commit is linked
curl -s http://127.0.0.1:7860/api/about                 # which commit is running
```

`deploy.sh` waits while CI is running, and skips a commit whose CI failed until it passes on a
re-run. If the app does not report the new commit on `/api/about` within two minutes of
starting, or it lists an agent as unavailable (or built against another contract) that it did not
before the switch, it puts the previous release back, records the commit in `failed-commits`, and
the deploy unit fails, which `systemctl --failed` shows. An agent that was already down does not
roll a release back.

`deploy.sh` runs nothing as root and needs no sudo rule. To restart the services it writes
`/opt/data-director/restart-requested`, and `data-director-restart.path`, which root installed,
restarts the target's units, the agents four at a time (`DD_RESTART_BATCH`) and the app last, so
that sixteen agents do not load at once. The path unit can do that one thing and no other. If it is not
active, `deploy.sh` puts the link back and the deploy unit fails on every pass, while the old
release goes on running: the About page shows an old commit. Re-run `install.sh` to install and
start it, or on a host where sudoers or `install.sh` is out of reach:

```bash
sudo install -d /usr/local/lib/data-director
sudo install -m 0755 /opt/data-director/current/deploy/restart.sh /usr/local/lib/data-director/restart.sh
sudo install -m 0644 /opt/data-director/current/deploy/systemd/data-director-restart.{path,service} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now data-director-restart.path
```

A deployment that failed to restart needs this once. If the About page still shows an old commit
afterwards, see [The app shows an old commit](#the-app-shows-an-old-commit).

### A build and a switch on a small VM

A build (`uv sync`, two `npm ci` runs, two front-end builds) beside the live stack can push a
small VM into swap: on 24 November 2026 a build that takes about two minutes on an idle VM took
twenty with a workshop running (see [Sizing](#sizing)), and the restart that followed started every service at once
([#1616](https://github.com/data-director-agent/data-director/issues/1616)). So:

- The deploy unit runs at the lowest CPU and disk priority, with a memory budget: slowed past
  `MemoryHigh=1G`, killed past `MemoryMax=1500M`, and Node limited to a 768 MB heap
  (`NODE_OPTIONS`). A killed build leaves no `.built`, and the next pass starts it again.
- A pass does not start a build while less than `DD_DEPLOY_MIN_MEMORY_MB` (600) is available. It
  says so in `journalctl -u data-director-deploy`, records nothing, and tries again in five
  minutes. A VM that always sits below the figure never deploys: lower it, or set `0`.
- A built release is not switched in while the app is running a turn (`BusyWorkers` on the app's
  loopback-only `/server-status`). It stays built, and the pass that sees no turn switches at once. After
  `DD_DEPLOY_BUSY_LIMIT_MIN` (120) minutes it switches anyway. `deploy.sh --force` waits for neither.
- The restart goes by batches, as above.

To deploy a commit by hand anyway, or to retry one that failed to start (after removing it from
`failed-commits`):

```bash
sudo -u datadirector /opt/data-director/current/deploy/deploy.sh --force
```

To roll back by hand, point `current` at an earlier release and restart:

```bash
sudo -u datadirector ln -sfn /opt/data-director/releases/<sha> /opt/data-director/current
sudo systemctl restart data-director.target
```

The timer will move it forward again at the next new commit on `main`. To hold the VM on one
release, pause deployments (below), or stop the timer:
`sudo systemctl disable --now data-director-deploy.timer`.

### Holding deployments back

A restart signs nobody out: sessions are kept in `/var/lib/data-director/app-sessions/` and
outlive it. But while the app restarts, for up to a minute or two, it does not answer: pages show
"Data Director is restarting" and requests fail. During a workshop or a demonstration, hold
deployments back so that a merge to `main` does not restart it.

Hold them back until a time, after which the next pass removes the pause and deploys as usual,
so a pause cannot be forgotten:

```bash
echo 2026-11-24T18:00Z | sudo -u datadirector tee /opt/data-director/deploy.paused
```

Or until the file is removed:

```bash
sudo -u datadirector touch /opt/data-director/deploy.paused
```

Lift the pause early:

```bash
sudo rm /opt/data-director/deploy.paused
```

While paused, each pass says so in `journalctl -u data-director-deploy`, and `data-director doctor`
reports it. A file that does not hold a time `date` can read holds deployments back until it is
removed. `deploy.sh --force` deploys through a pause. Without a pause, a deployment still waits
for the turns running, for up to two hours ([A build and a switch on a small VM](#a-build-and-a-switch-on-a-small-vm)). A crash still restarts the app
(`Restart=on-failure`), and still signs nobody out.

### The app shows an old commit

Every pass builds the new commit, and the About page (`/api/about`) still reports an old one.
Compare what is linked, what is running and what has failed:

```bash
readlink /opt/data-director/current                     # the release linked
curl -s http://127.0.0.1:7860/api/about                 # the commit running
ls -t /opt/data-director/releases | head -3             # the releases built, newest first
cat /opt/data-director/failed-commits                   # commits that did not start
journalctl -u data-director-deploy -n 50                # why each pass stopped
```

The usual cause is that `deploy.sh` itself cannot finish a pass. The timer runs the copy of
`deploy.sh` in the live release (`current`), so a copy that cannot restart the services, for
example one that still asks for a sudo rule the host has withdrawn, builds each new release,
links it, fails to restart, puts the old link back, and never reaches the release that has the
fix. CI is not at fault: "CI passed" is green on those commits.

`deploy.sh --bootstrap` breaks the loop. It points `current` at a release that is already
built, restarts, and waits for the app to report that commit. It fetches nothing, checks no CI,
builds nothing and does not record a failure. Without a commit it takes the newest release that
finished building; with one (a unique prefix is enough) it takes that release. Run the copy in
the release you want, not the one in `current`, so that the script that runs is the fixed one.
It restarts through the path unit as the deploy user, or directly as root:

```bash
ls -t /opt/data-director/releases | head -3     # pick a release built after the fix
sudo -u datadirector /opt/data-director/releases/<sha>/deploy/deploy.sh --bootstrap
# or, where sudo may not run commands as datadirector:
sudo /opt/data-director/releases/<sha>/deploy/deploy.sh --bootstrap
```

If the app does not report the release within two minutes, `--bootstrap` puts the previous link
back and exits with an error. After it succeeds, the next pass of the timer runs the new
`deploy.sh` and deploys the newest commit on `main` that passed CI, as usual.

A release built before `--bootstrap` existed has no such option. On a VM whose releases all
predate it, do the same by hand once, as root, with a release built after the fix to the restart:

```bash
sudo ln -sfn /opt/data-director/releases/<sha> /opt/data-director/current
sudo systemctl restart data-director.target
```

## Problem reports

The app's "Report a problem" page files a GitHub issue for the person, who needs no GitHub
account ([The app](../docs/specs/app.md)). It is off until the app holds a credential for GitHub,
and the page says so. Issues are public. Use a GitHub App; a personal token is the fallback
([below](#a-token-instead)). Set one, not both: the app stops at start-up if it finds both.

### Create the GitHub App

An organisation owner does this once, at the organisation's **Settings → Developer settings →
GitHub Apps → New GitHub App**.

1. Name it (for example `data-director-feedback`; issues appear as `<name>[bot]`) and give any
   homepage URL, such as the repository's.
2. Untick **Webhook → Active**. The app calls GitHub; GitHub never calls it.
3. Under **Repository permissions**, set **Issues** to **Read and write**. Leave every other
   permission at "No access" (GitHub adds Metadata: read itself).
4. Under **Where can this GitHub App be installed?**, choose **Only on this account**.
5. **Create GitHub App**. Note the **App ID** at the top of its settings page.
6. Under **Private keys**, **Generate a private key**. GitHub downloads a `.pem` file once; keep it
   to install below, then delete your copy.
7. **Install App** (left menu), choose the organisation, **Only select repositories**, and pick
   `data-director`. The installation's ID is the number at the end of the installation's URL
   (`.../settings/installations/<id>`); the app finds it itself, so it is optional.

### Give the app its key

```bash
sudo install -d -m 0700 /etc/data-director/credentials/app
sudo install -m 0600 /path/to/downloaded.pem /etc/data-director/credentials/app/feedback-github-app.pem
shred -u /path/to/downloaded.pem
sudo systemctl edit data-director-app.service   # add the lines below
sudo systemctl restart data-director-app.service
```

```ini
[Service]
LoadCredential=feedback-github-app.pem:/etc/data-director/credentials/app/feedback-github-app.pem
Environment=DD_FEEDBACK_GITHUB_APP_ID=<the App ID>
Environment=DD_FEEDBACK_GITHUB_APP_PRIVATE_KEY_FILE=feedback-github-app.pem
```

The drop-in is not shipped, because a unit with `LoadCredential=` does not start if the file is
missing, and the app should start without reports. To name the installation instead of letting
the app find it, add `Environment=DD_FEEDBACK_GITHUB_APP_INSTALLATION_ID=<id>`.

Test it by filing a report from the app. The issue should appear in the repository, opened by
`<name>[bot]`. If the page says the report was not filed, `journalctl -u data-director-app`
shows what GitHub answered: `401` means the App ID or key is wrong, `404` that the App is not
installed on the repository, and `403` that its Issues permission is missing (an owner must
accept a changed permission on the installation).

To rotate the key, generate a second one in the App's settings, replace the file, restart the
app, and then delete the old key in GitHub.

### A token instead

A fine-grained personal access token for this repository only, with Issues: write and nothing
else, also works. It belongs to the person who made it and expires, so make it from a dedicated
service account; issues are filed as that account.

```bash
sudo install -d -m 0700 /etc/data-director/credentials/app
sudo install -m 0600 /dev/stdin /etc/data-director/credentials/app/feedback-github-token
# paste the token, then Ctrl-D
sudo systemctl edit data-director-app.service   # add the lines below
sudo systemctl restart data-director-app.service
```

```ini
[Service]
LoadCredential=feedback-github-token:/etc/data-director/credentials/app/feedback-github-token
Environment=DD_FEEDBACK_GITHUB_TOKEN_FILE=feedback-github-token
```

### Either way

`DD_FEEDBACK_REPO` in `/etc/data-director/app.env` names another repository
(`owner/name`; default `data-director-agent/data-director`). The version and commit that reports
carry come from the app's package version and `releases/<sha>/REVISION`.

## Secrets

An agent that calls a hosted model holds the key itself. The app never does, and the key never
appears in a run, a trace or an export ([Policy and identity](../docs/specs/policy-and-identity.md)). The orchestrator and nine
advisors can call a model, and the advisors do by default. The model-backed orchestrator runs only while
`deployment.yaml` names it, and `apply` refuses to turn it on before it has its key. The steps to
supply a key, turn an agent on, rotate a key and read a start-up error are in the operations
guide, [AI models](../docs/guide/operations/ai-models.md).

```bash
sudo data-director secret set orchestrator-model anthropic-api-key   # prompts; the value is not shown
sudo data-director secret set advisor-policy fairsharing-password    # any secret the agent reads as <NAME>_FILE
sudo data-director secret set advisor-policy open-policy-finder-api-key   # Jisc Open Policy Finder
sudo data-director secret list
```

Set the policy advisor's Open Policy Finder key on every deployment people use. The agent starts
without it but cannot check funders' and journals' open access policies: a run that finds no
policy for one then reports that it could not search (abstained, `registry_unavailable`), not
that there is none. `data-director doctor` notes each optional key an agent is missing.

Jisc licenses Open Policy Finder's data under CC BY-NC-ND 4.0 and its API is for non-commercial
use, so set the key only on a deployment run for research and not for a fee or commercial
advantage, and do not share the key: each deployment's operator requests its own from Jisc
([terms and credit](../agents/advisor-policy/data/open-policy-finder/SOURCE.md)).

`data-director secret` is `deploy/secret.sh` from the clone, which can also be run directly.

A secret is a root-only file, `/etc/data-director/credentials/<agent>/<secret>`. Its name maps to
the variable the agent reads: `anthropic-api-key` to `ANTHROPIC_API_KEY_FILE`,
`fairsharing-password` to `FAIRSHARING_PASSWORD_FILE`, `open-policy-finder-api-key` to
`OPEN_POLICY_FINDER_API_KEY_FILE`. `credentials.sh` writes one drop-in
per agent, `data-director-agent@<agent>.service.d/credentials.conf`, with a `LoadCredential=` and
an `Environment=` line for each file there. systemd copies the file into that unit's own
credentials directory, so no other agent can read it although all run as one user.

systemd does not start a unit whose credential file is missing (`status=243/CREDENTIALS`, "Failed
to set up credentials"), so the drop-in names only the files present and goes with the last of
them. Every advisor that can call a model does so by default, so `apply` refuses to turn one on
until it has a key, a model broker credential, or its own file sets its switch to `template`
([AI models](../docs/guide/operations/ai-models.md#which-agents-call-a-model)). Anything else in the directory (a
directory, an empty file, a name that is not lower-case words joined by hyphens) is left out and
reported. `secret.sh` rewrites the one agent's drop-in and restarts it if it is running;
`install.sh` rewrites every agent's, so a secret put in place by hand takes effect when it runs.

## Backups

Every night `data-director-backup.timer` runs `backup.sh` as root. It writes one directory,
`/var/backups/data-director/<UTC time>/`, that holds everything needed to rebuild the deployment
on another VM:

| File | What it holds |
|---|---|
| `config.tar.gz` | `/etc/data-director`: `deployment.yaml`, every `.env`, and **every secret** in `credentials/` |
| `units.tar.gz` | The systemd drop-ins (`/etc/systemd/system/data-director*.d`), such as a feedback key's |
| `state.tar.gz` | `/var/lib/data-director/.sign-in`, and any runs set aside before sign-in |
| `store-<name>.tar.gz` | Each store kept in a directory: `runs`, `projects`, `workbench-runs` |
| `db-<name>.pgdump` | Each database a store names (`pg_dump --format=custom`), once per database |
| `broker.sqlite3` | The [model broker](#the-model-broker)'s store, people's sealed keys and token counts, once the broker has run |
| `gateway.pgdump` | The [LiteLLM gateway](#the-litellm-gateway)'s database, its keys, budgets and spend, dumped inside its own container while it runs |
| `MANIFEST`, `SHA256SUMS` | Where each store was, the release that ran, and a checksum of each file |

Each store is backed up from where the services keep it: the directory the unit sets, or the
`DD_RUNS_DIR` and `DD_PROJECTS_DIR` that `app.env` and `workbench.env` give in its place, a
directory or a `postgresql://` URL ([Storage](../docs/specs/storage.md)). Python and npm caches in
`/var/lib/data-director` and the releases are not backed up: a release is rebuilt from `main`.
Nor are the sessions (`app-sessions/`, `workbench-sessions/`): after a restore, people sign in
again, and no session that was signed out comes back.

A store in a directory is copied while the app and the workbench are stopped, because the file
backends append to their logs as they run; they are started again as soon as the copy is done,
usually within seconds, and also if the copy fails. A database is dumped while it runs. The model
broker's store, `/var/lib/data-director-model-broker/broker.sqlite3`, is copied with SQLite's online
backup while the broker runs, so the broker is not stopped. A backup appears under its final name
only when it is whole.

```bash
sudo data-director backup                                    # back up now
ls /var/backups/data-director                                # the backups, oldest first
journalctl -u data-director-backup -n 50                     # what each night did
systemctl list-timers data-director-backup.timer             # when it next runs
```

### How long backups are kept

`DD_BACKUP_KEEP_DAYS` in `/etc/data-director/backup.env`, 30 by default, is how many days a backup
is kept; the newest is never deleted. `DD_BACKUP_DIR` there moves the backups elsewhere.

A backup holds the personal data in the stores: who signed in, what they wrote, and the runs made
for them ([#156](https://github.com/data-director-agent/data-director/issues/156)). A person's
data deleted from the stores stays in the backups until the last one that holds it is deleted, so
the retention period bounds how long deletion takes. Choose it with the data protection officer of
the hosting institution and say it in the privacy notice. TODO(#156): the period and what
deletion means for a backup are not decided yet.

### Keep a copy off the VM

A backup on the VM's own disk does not survive the loss of the VM. Copy each one somewhere else
that is as well protected as the VM, since a backup holds every secret: the ORCID client's, each
model key and the feedback key. For example, from a host that may log in to the VM:

```bash
rsync -a --delete admin@data-director.example.ac.uk:/var/backups/data-director/ /srv/backups/data-director/
```

Whoever holds a copy holds the secrets: after one is lost, rotate them
([AI models](../docs/guide/operations/ai-models.md), [Problem reports](#problem-reports)).

A backup holds both people's own model keys, sealed, in `broker.sqlite3`, and the key that unseals
them, `credentials/model-broker/key-encryption-key` in `config.tar.gz`. Whoever holds a copy can
therefore read every key people have enrolled. That is accepted: a backup already holds every
other secret of the deployment, and must be guarded as well as the VM, and a backup without the
key-encryption key could not restore the enrolments. After a copy is lost, replace the
key-encryption key and move the broker's store aside while the broker is stopped, so that people
enrol their keys again; keys sealed under the old one no longer open, and a call on one fails. Ask
the people who had enrolled to revoke their keys with their providers
([The model broker](../docs/guide/operations/model-broker.md)). TODO(#37): whether the
key-encryption key should be kept apart from the backups, which the threat model decides.

### A store in PostgreSQL

`install.sh` installs `postgresql-client`, whose `pg_dump` must be of the server's major version or
newer; on Ubuntu, take a newer one from the PostgreSQL project's apt repository if the server is
newer than the distribution's. `backup.sh` reaches the database with the `postgresql://` URL and the
`PG*` settings (`PGHOST`, `PGPASSFILE`, …) in the same file as the store's setting, as the app does.
It dumps the whole database the URL names, so give the deployment a database of its own.

## Restore on a clean VM

To move a deployment, or to rebuild it after losing the VM, on a new Ubuntu VM:

1. Point the site's DNS name at the new VM, then set it up as in [Set up the VM](#set-up-the-vm),
   steps 1 and 2, with the same `--domain`; certbot needs the name to reach the new VM.
   `install.sh` stops, asking for the ORCID client: leave that, since the backup holds it.

2. Copy the backup onto the VM, as root, and restore it:

   ```bash
   sudo install -d -m 0700 /var/backups/data-director
   sudo rsync -a /srv/backups/data-director/20261110T024300Z /var/backups/data-director/   # or scp
   sudo data-director restore /var/backups/data-director/20261110T024300Z
   ```

   `restore` checks every file against `SHA256SUMS` before it changes anything, and refuses a
   damaged backup. It puts back `/etc/data-director`, the drop-ins, the sign-in marker, each
   store, where the restored settings say it is kept, and the model broker's store, owned by
   `data-director-broker` with mode 0600, and starts nothing. It refuses to write over
   a store that already holds something; `--force` moves such a directory aside to
   `<store>.before-restore-<time>`, and drops and replaces a database's tables; it moves the
   broker's store aside in the same way.

   A backup that holds the LiteLLM gateway's database (`gateway.pgdump`) needs the gateway
   running to restore into: in step 1, run `install.sh` with `--gateway` as well. `restore`
   then stops the gateway, replaces its database with the backup's (the new gateway's own
   key and tables go; only one that has spend counts as holding something), gives it the
   restored database password, and leaves it stopped; `install.sh`, run next, starts it.

   For a store in PostgreSQL, the database must exist and be reachable with the restored
   settings before `restore` runs, with the same name and owner as before; for a server on the VM:

   ```bash
   sudo apt-get install -y postgresql
   sudo -u postgres createuser dd && sudo -u postgres createdb --owner dd dd
   ```

3. Run the installer again. It finds the restored ORCID client, builds and starts the current release of `main`, and enables
   the timers. The sign-in marker is restored, so it does not set the restored runs aside.

   ```bash
   sudo deploy/install.sh --domain data-director.example.ac.uk
   sudo data-director doctor
   ```

   A store in PostgreSQL restored from an older release has an older schema; `doctor` says so,
   and `dd-harness storage migrate` from the live release, run as the service user, brings it up
   to date ([Storage](../docs/specs/storage.md)).

4. Sign in, and check that a project and a run from before the backup are there.

People signed in before are signed out, as after any restart. Anything stored after the backup was
made is not on the new VM.

Try this once on a spare VM before it is needed, and after any change to `backup.sh`.

## Changing the deployment

- **`deploy.sh` and `wait-for-ports.sh`** run from the live release, so a change to them is
  deployed like any other; `deploy.sh`'s change takes effect from the pass after the one that
  ships it. A `deploy.sh` that cannot finish a pass blocks its own replacement; recover with
  `deploy.sh --bootstrap` from a release that has the fix
  ([The app shows an old commit](#the-app-shows-an-old-commit)).
- **The units, the NGINX site and `backup.sh`** are installed by root, not from the release, so that a commit
  to `main` cannot change whom the services run as. After merging a change to them, pull the
  clone and run `sudo deploy/install.sh --domain …` again. `deploy.sh` logs a warning while the
  installed units differ from the live release's.
- **An agent** added to `app/config/agents.yaml` also needs `agents/<name>.env` with its port;
  `scripts/check_deploy.py`, run in CI, fails until the two agree. Nothing else names it: once
  the release that adds it is live, `sudo data-director apply` starts it, and `doctor` says so
  until then ("not yet what deployment.yaml says").
- **What runs** is `/etc/data-director/deployment.yaml`. Change it with
  `sudo data-director edit`: it opens a copy in your editor (as you, not as root), saves it only
  once it is valid, says what would change and offers to apply it. `sudo data-director apply`
  applies the file as it stands. Both run from the clone as root and never from a release, so
  `deploy.sh` cannot run them. `apply --check` says what would change.

## Removing access

Who may sign in is `access` in `/etc/data-director/deployment.yaml`, which `apply` copies into the
profile ([Configuration](../docs/guide/operations/configuration.md#who-may-sign-in)). Without it,
`apply` writes `admit: listed`: only the iDs under `access.allow`, the steward teams' members and
the administrators may sign in. Changing it needs no release.

To stop one person using the instance:

1. `sudo data-director edit`, and add their ORCID iD URL under `access.block` (and take it off
   `access.allow`, `administrators` and any steward team).
2. Let `edit` apply it, or run `sudo data-director apply`. The app restarts with the new profile.
   Their session ends at their next request, and the sign-in page tells them that their account
   cannot use this instance. A run they had already started finishes; their projects and runs are
   kept.
3. Check the journal for the `session.ended` or `sign-in.failed` record with reason
   `not-admitted` (`journalctl -u data-director | grep not-admitted`).

Signing in is not the only way in. Depending on what the person held, also:

- **Their model account.** If they added their own, it stays sealed in the broker, and is used
  only for runs that act for them, which they can no longer start.
- **Keys you gave them.** Rotate any agent's model key, the problem-report token or GitHub App key
  ([Problem reports](#problem-reports)), and any other secret they saw
  (`sudo data-director secret set …`).
- **The VM.** Remove their account and their key from `~/.ssh/authorized_keys`. SSH also reaches
  the admin service, which shows everyone's runs ([The admin service](#the-admin-service)).
- **The repository.** Revoke a deploy key they could read, and their GitHub access if they had it.

To close an instance to everyone not listed, set `access.admit: listed` (or leave `access` out);
to open it to anyone with an ORCID iD, set `access.admit: anyone`. An ORCID-only instance cannot
require a second factor at sign-in (TODO(#293)).

## Moving a VM from the operator and password to sign-in

Pull the repository, delete the `DD_PRINCIPAL_*` lines from `app.env`, set the ORCID client as in
step 3 and run `sudo deploy/install.sh --domain …`. It stops the services and moves the run store
to `/var/lib/data-director/runs.before-sign-in-<date>`, because a store holds no run for a person
who signed in beside runs recorded for an operator. Then remove the password file,
`sudo rm /etc/nginx/data-director.htpasswd`.

A VM signing people in before `access` existed admits anyone with an ORCID iD. Its next `apply`
writes `admit: listed`, which admits only the listed iDs, stewards and administrators: before it,
add `access` to `deployment.yaml` with the people who use it under `allow`, or `admit: anyone` to
keep it open ([Removing access](#removing-access)). `apply` says which it will do.

## Container images

Each push to `main`, and each release of the app, publishes one image that holds the app, its
built shell and every in-tree agent: `ghcr.io/data-director-agent/data-director`, for
`linux/amd64` and `linux/arm64` (`.github/workflows/images.yml`, built from
`docker/release.Dockerfile`). It is an alternative to building on a VM as this page does, for a
deployment elsewhere (#222). It serves the browser scanner's bundle at `/inventory-bundle/`,
built in a stage of its own, so **Describe a folder in this browser** is offered. It holds no Node or uv, runs as a non-root user (uid 10001) and
reports the commit it was built from at `GET /api/about`.

| Tag | What it is |
|---|---|
| `edge` | the newest commit on `main` |
| `0.3.0-alpha.8`, … | the app's released version; the other packages' versions are in the image's `org.data-director.package-versions` label |
| `sha-<short>` | one commit |

No `latest` is published while every package is alpha. Every image carries an SBOM and build
provenance; check where one was built with

```sh
gh attestation verify oci://ghcr.io/data-director-agent/data-director:edge \
  --repo data-director-agent/data-director
```

The command picks the service. The app is the default; each agent is its console script:

```sh
docker run --rm ghcr.io/data-director-agent/data-director:edge \
  dd-advisor-quality serve --host 0.0.0.0 --port 8102 --public-url http://advisor-quality:8102
```

`docker/compose.image.yaml` runs the whole stack from the image, each agent at the name and port
of `docker/agents.yaml`, which the app reads there. CI smoke-tests every image with it
(`python3 scripts/smoke_image.py --image …`). To try it:

```sh
DD_PRINCIPAL_ID=https://orcid.org/0000-0002-1825-0097 DD_PRINCIPAL_NAME="A. Researcher" \
  docker compose -f docker/compose.image.yaml up --wait
```

The app reads the settings in [`config/examples/app.env`](../config/examples/app.env) and the
agents those in [`config/examples/agents.env`](../config/examples/agents.env); give them in files
named by `DD_APP_ENV_FILE` and `DD_AGENTS_ENV_FILE` (relative to `docker/`). The model-backed
orchestrator starts only with `--profile llm` and a model key. The advisors whose models are
otherwise on by default run here with their setting at `template` (`DD_STANDARDS_EXPLAINER`,
`DD_POLICY_ADVISOR`, `DD_REPOSITORY_EXPLAINER`, `DD_DOCUMENTATION_WRITER`, `DD_DMP_MATCHER`,
`DD_RIGHTS_INTERPRETER`, `DD_FAIRNESS_WRITER`, `DD_ETHICS_READER` and `DD_METADATA_SUGGESTER`); to
turn a model on, export its setting as `model` in the shell and give the agent a key.
Runs and projects are written to `/runs` and `/projects`, which should be volumes. Without ORCID
sign-in every run acts for the operator and the app authenticates nobody, so publish its port on
loopback only, as the Compose file does, and put NGINX in front as on the VM.

## Not done yet

- TODO(#144): no notice reaches anyone when a deployment fails; the journal and
  `systemctl --failed` are the record.
- TODO(#145): GitHub does not show what is deployed.
