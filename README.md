# IOWAP

**Inter-Node Offload · Workload Advertisement · Protocol**  
*The Distributed Node Capability Framework*

![IOWAP wordmark](assets/logo.png)

[![Tests & Linting](https://github.com/iowap-org/iowap/actions/workflows/test-lint.yml/badge.svg)](https://github.com/iowap-org/iowap/actions/workflows/test-lint.yml)
[![Security Scan](https://github.com/iowap-org/iowap/actions/workflows/security-scan.yml/badge.svg)](https://github.com/iowap-org/iowap/actions/workflows/security-scan.yml)
[![Docs Validation](https://github.com/iowap-org/iowap/actions/workflows/docs-validate.yml/badge.svg)](https://github.com/iowap-org/iowap/actions/workflows/docs-validate.yml)

---

I only want a picture. I built a capability-based execution fabric.

The origin is embarrassingly simple. I wanted to generate an AI image on my Mac
Mini — it has the GPU, it runs MLX/mflux. But my AI agent doesn't live on the
Mac. It runs in a VM on my Proxmox server. So every time I asked for a picture,
the agent had to reach across the network to a machine that wasn't its own.

That gap — *the thing that thinks* and *the thing that does* living on different
boxes — is the whole reason IOWAP exists. Not a grand architecture. Just: the
Mac can generate images, the VM can't, and I wanted the VM to be able to ask the
Mac to do it.

So I built a minimal coordinator. Nodes claim what they can do, the relay connects
them, and workloads get routed to whatever node actually has the capability.
No orchestration, no micro-managing — just matching capability to task.

For a picture. I built a whole platform and never stopped.

```text
iowap-org/
├── iowap              ← this repo (meta: story + architecture)
├── iowap-server       ← relay server: API, scheduler, auth, DB, dashboard
├── iowap-node         ← node framework: daemon, CLI, handlers
├── iowap-storage      ← reference storage node (docker)
├── iowap-ha           ← Home Assistant: HAOS app (node container) + thin integration
├── iowap-federation   ← federation node: bridge capabilities between relays (E2EE)
├── iowap-hermes-integration ← Hermes desktop: fleet control surface (plugin)
├── iowap-client-mcp    ← MCP toolkit: curated iowap-cli toolset for
│                           MCP-speaking agents
├── iowap-docker       ← docker images: base, server, storage, flow
└── iowap-docs         ← documentation: setup, concepts, API reference
```

---

## Repos

### Core

| Repo | Description |
| ---- | ----------- |
| [iowap](https://github.com/iowap-org/iowap) | Meta-repo — story, architecture, links (this repo) |
| [iowap-server](https://github.com/iowap-org/iowap-server) | Relay server — purpose-agnostic scheduler, API, auth, database, dashboard |
| [iowap-node](https://github.com/iowap-org/iowap-node) | Node framework — daemon, CLI, capability management, handler runner. Build and register your own node |

### Reference / official nodes

| Repo | Description |
| ---- | ----------- |
| [iowap-storage](https://github.com/iowap-org/iowap-storage) | Storage node — file storage, retrieval, and bridging for the IOWAP ecosystem |
| [iowap-paperless](https://github.com/iowap-org/iowap-paperless) | Document-management node — Paperless-ngx wrapped as ordinary IOWAP capabilities: upload, search, tag, inbox, ingest watcher |
| [iowap-flow](https://github.com/iowap-org/iowap-flow) | Flow runner — plan/fan-out/join orchestrator node (minimal Kanban) for the relay cluster |
| [iowap-ha](https://github.com/iowap-org/iowap-ha) | Home Assistant — HAOS app (node container) + thin custom integration for submissions |

### Clients

| Repo | Description |
| ---- | ----------- |
| [iowap-hermes-integration](https://github.com/iowap-org/iowap-hermes-integration) | Hermes desktop plugin — fleet status, task submission & tracking from the desktop app |
| [iowap-client-mcp](https://github.com/iowap-org/iowap-client-mcp) | MCP stdio server — curated iowap-cli toolset: relay status, fleet, capabilities, task submit/result, artifact download, docs, so agents don't relearn the node CLI's pitfalls |

### Network extensions

| Repo | Description |
| ---- | ----------- |
| [iowap-federation](https://github.com/iowap-org/iowap-federation) | Federation node — bridge capabilities between relays. Inbox/Outbox, transport-agnostic. **V1 implemented end-to-end on main** — pairing-gated handshake (sign keys pinned via hello, T-252), envelope v2 (PyNaCl secretstream hybrid, Outbox-seal; plaintext gate closed, `http://` opt-in), sync + async return legs, capability exchange, grants + bilateral fair-use (relay-confirmed limits beat config). Security waves 3× addressed (issues #4/#5/#6, Gates 3/4/5 PASS). *Pending owner decisions: `envelope_v2_only` cut-over + key rotation (S1/S2)* |

### Distribution & documentation

| Repo | Description |
| ---- | ----------- |
| [iowap-docker](https://github.com/iowap-org/iowap-docker) | Docker images — packaging layer: base, server, storage & flow |
| [iowap-docs](https://github.com/iowap-org/iowap-docs) | Documentation — setup, concepts, API reference, node guides |

## Quick Start

Two containers: the relay server (schedules and routes) and a node that
provides a capability.

```bash
# 1. Start the relay server
docker run -d --name iowap-server -p 8788:8788 \
  ghcr.io/iowap-org/iowap-server:latest

# Expect {"status": "ok", "version": ..., "mode": "core"} from:
curl http://localhost:8788/health

# The entrypoint prints the master admin seed on first start - use it once to
# log in at http://localhost:8788 and create your human admin.

# 2. Run a node (example: storage)
# keep the state volume - it holds the node identity
docker run -d --name iowap-storage \
  -e RELAY_URL=http://host.docker.internal:8788 \
  -v iowap-storage-state:/home/appuser/.relay \
  ghcr.io/iowap-org/iowap-storage:latest

# The node registers as "pending" - approve it in the relay dashboard
# (dashboard -> nodes) or via the admin API. Only approved nodes claim work.

# 3. Submit a task with the approved node's runtime token (rt_ - issued once
# at approval, re-issued via the admin token endpoint if lost)
curl -X POST http://localhost:8788/relay/v2/scheduler/task-simple \
  -H "Authorization: Bearer <node-token>" \
  -H "Content-Type: application/json" \
  -d '{"capability": "storage.archive", "payload": {"path": "/data"}}'
# -> {"task_id": "...", "stage_id": "...", "status": "pending", "capability": "storage.archive"}
```

Track task progress on the dashboard or with `iowap-cli task wait <task_id>`
(see [iowap-docs → CLI reference](https://github.com/iowap-org/iowap-docs)).
Full setup, capability publishing and admin workflows live in
[iowap-docs](https://github.com/iowap-org/iowap-docs).

## Drift alarm

Pin states across the suite are watched so a stale pin stays invisible for at
most a day — instead of being rediscovered by hand after the third bug of the
same class (`suite review 2026-12-12, cross-section Q4`).

[`drift-alarm.yml`](.github/workflows/drift-alarm.yml) runs daily (plus on
`workflow_dispatch`) with one job per check. It is **alarm-only**: it fails
with a `::error`/`::warning` annotation and a clear message, and never bumps,
commits or fixes anything itself.

| Check | Watches | Alarm when |
| ----- | ------- | ---------- |
| `ha-vendor` | wheel vendored at [`iowap-ha`:`iowap/vendor`](https://github.com/iowap-org/iowap-ha) vs newest `wheel-v*` tag on [iowap-node](https://github.com/iowap-org/iowap-node) | ≥ 2 releases behind (behind-by-1 is tolerated) |
| `manifest` | [`dashboard/manifest.json`](https://github.com/iowap-org/iowap-hermes-integration) version vs `plugin.yaml` version | any drift |
| `docker-gitlink` | [`iowap-docker`:`universal-node/mcp`](https://github.com/iowap-org/iowap-docker) submodule pointer vs newest `bridge-v*` tag | ≥ 1 release behind, or pointer not on a tag |
| `compose-digest` | `:latest` image refs in the [iowap-universal-node](https://github.com/iowap-org/iowap-universal-node) bridge compose | any `:latest` ref — **info alarm only (non-blocking `::warning`)** |

Notes:

- `bridge-v*` tags live in `iowap-universal-node`, the repo the submodule
  points at (not in the private `iowap-bridge-daemon`, which only carries
  `v0.x.y` tags).
- All checked repos are public, so the default `GITHUB_TOKEN` suffices. If the
  org ever goes private, set a repo secret `GH_READONLY_PAT` (read scope;
  no push rights are needed — annotations are the alarm channel).

The same checks run locally (for repos without CI infrastructure, or for
crontab use). The script reads everything live from the GitHub API — local
clones are never consulted, because they go stale:

```bash
python3 tools/check_drift.py                 # all checks; exit 1 on blocker alarm
python3 tools/check_drift.py --check manifest  # single check
# crontab, daily 10:47 CET:
47 10 * * *  python3 /path/to/iowap/tools/check_drift.py >> /tmp/drift-alarm.log 2>&1
```

Exit codes: `0` = no blocker alarm (info-level alarms don't fail the run),
`1` = at least one blocker alarm, `2` = operational error (GitHub API
unreachable — the check could not produce a verdict).

When a check alarms, fix the pin by hand (bump the vendored wheel via
`vendor-wheel.yml`, sync the manifest, move the submodule pointer, or replace
`:latest` with an immutable `image@sha256:<digest>` pin). The alarm is the
reminder, not the fix.

## Architecture

**Relay routes. Nodes execute. Flows compose. Federation extends.**

The relay server is a purpose-agnostic scheduler — it answers *WHERE can this
task run?* Nodes execute handlers — they answer *HOW is one capability
executed?* Flow runner composes capabilities into sequences — it answers *WHAT
sequence of tasks should happen?* — and it does so from one of those nodes,
not from the relay. The relay never composes and never orchestrates; where a
sequence matters, an optional flow node is the orchestrator.

```text
┌──────────┐    heartbeat/capabilities    ┌──────────┐
│  NODE A  │ ◄───────────────────────────► │  RELAY   │
│ (GPU)    │                               │  SERVER  │
└──────────┘    claim/submit tasks         └────┬─────┘
┌──────────┐                                   │
│  NODE B  │ ◄─────────────────────────────────┤
│ (STORAGE)│                                   │
└──────────┘                                   │
┌──────────┐                                   │
│  NODE C  │ ◄─────────────────────────────────┤
│ (CUSTOM) │                                   │
└──────────┘                                   │
                                    ┌──────────┴──────────┐
                                    │  DASHBOARD (iFrame)  │
                                    └─────────────────────┘
```

---

## Position

IOWAP is not an agent-communication protocol, a tool gateway, a workflow
engine, or a task queue — and it does not compete with them. The closest
neighbors, and where IOWAP differs:

- **A2A (Agent2Agent)** — a standard for agent↔agent communication
  (agent cards, task delegation). IOWAP routes *between machines* via
  capability claims; agents are one client among several. A2A could ride on
  IOWAP as a capability adapter node — not the other way round.
- **MCP / MCP gateways** — centralized tool and MCP-server distribution for
  agent processes. IOWAP operates below that layer: independent node daemons
  on real devices, with heartbeat, load, and claim-based scheduling. An MCP
  gateway would run *as a node*.
- **Task queues (Celery, Asynq, taskiq)** — same mechanical layer, but
  workers are deployed instead of advertising themselves. No capability
  discovery, no heterogeneous device fleet.
- **Multi-agent frameworks (Autogen, agent-framework, swarms)** — they
  orchestrate agents inside one runtime. IOWAP is the device fabric *below*
  the agents.
- **Workflow tools (n8n, Activepieces)** — their "node" is a graph step in
  one engine. IOWAP nodes are independently running machines, and the flow
  runner composes *across* them.

The one-liner: **the relay answers WHERE a task can run, nodes answer HOW,
flows answer WHAT — the relay itself orchestrates nothing; composition is the
flow node's job.**

## License

MIT — see [LICENSE](LICENSE).
