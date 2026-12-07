# ECA-RSI control-plane path: architecture

The control plane is the only way ECA-RSI runs: Temporal workflows, a HyperQueue warm pool, and a model-turn service, processing many datasets at once (formerly the `gen2` branch). The local path (`eca-rsi run`, one process per dataset) was removed in 0.4.0. Module names follow the code. Start with [OVERVIEW.md](../OVERVIEW.md); the reasons behind the design are in [decisions/](../decisions/README.md).

## Layers

```
Operations        container/control-plane.sh (launcher, extracted from the control image)
                  container/worker-node.sh (a Slurm job that is itself a pool worker)
                  ops/ in this repository, linked as $BASE/ops (versions, gate, images, Periscope start)
──────────────────────────────────────────────────────────────────────────────────────
Control           ecarsi.control     Temporal workflow tree: dataset → unit → persample / crosssample / zoomin → agent
──────────────────────────────────────────────────────────────────────────────────────
Model turns       ecarsi.agent       durable inbox for model turns: session contract, dispatch, parallel reads,
                                     resident runners (one process per catalog model)
Warm pool         ecarsi.warm_pool   bounded compute requests: state (file protocol), backend (HyperQueue),
                                     worker, allocation, provision, budget
──────────────────────────────────────────────────────────────────────────────────────
Stage programs    ecarsi.stages      organize / persample / crosssample / zoomin / release. They run in the
                                     compute image, wrap the kernels and validate every model proposal on the host.
                                     contract is the shared model contract. evidence / execution plan the tool work.
──────────────────────────────────────────────────────────────────────────────────────
Kernels           osp · msp · zmip · standissect-lite        Model runtime: agent-harness-bridge (`harness_bridge`)
──────────────────────────────────────────────────────────────────────────────────────
Observation       Periscope (`ecarsi.ui.serve`), with the control-plane page at `/_control/`;
                  `ecarsi.observatory` provides that page and the `status` / `tokens` reports
```

Dependencies point downward. `control` calls `agent` and `warm_pool`. `agent` calls `warm_pool`. `stages` depends only on the file primitives of `warm_pool.state` and on library functions of the package. `stages` never imports `control` or `agent`. When `agent` needs a stage execution plan, it imports the `planner` module named in the session.

## Images

Everything runs from two Apptainer images.

| Image | File | Contents | Runs |
|---|---|---|---|
| Control image | `rsi-control-<stamp>.sif` | Temporal, PostgreSQL, HQ, the control Python environment, a snapshot of eca-rsi at `/opt/eca-rsi` | temporal, hq, scheduler, bridge, runners, coordinators, fleet-status, pruner |
| Compute image | `rsi-science-<stamp>.sif` | the kernels and numerical stack, HQ, the same eca-rsi snapshot | pool workers, Periscope |

Set `CODE=<checkout>` in the launcher to put a checkout first on `PYTHONPATH`. This setting shadows the snapshot for development. Production code is a published version (decision 0019): `ops/publish-version.sh`, the gate, `ops/set-current.sh`; only the Python environments and the shared components need a rebuilt image. See [container/README.md](../../container/README.md).

## Module map

| Package | Module | Role |
|---|---|---|
| `ecarsi.control` | `coordinator` | activities, `AgentWorkflow`, CLI (`worker`, `start-*`, `resume-*`, `status-*`), poll retry |
| | `temporal` | hosts Temporal Server and PostgreSQL from the control image; publishes `service.json` |
| | `dataset` `persample` `crosssample` `zoomin` | stage workflows |
| | `common` | what the stage workflows share: activity calls, `await_pool`, the stage query, `HISTORY_LIMIT`, the DEG fan-out |
| `ecarsi.agent` | `__init__` | handles submit, status, serve, and reconcile of turn requests; `adapter_path` names the pinned host code |
| | `dispatch` | sends a turn to the pool or to a resident runner; finished-cache keyed by inode |
| | `runner` | resident model-turn runners, one process per catalog model |
| | `session` | session contract: create, reset, validate_turn, and continuation; stops after repeated rejections |
| | `parallel` `tool_errors` | parallel read-only tools, argument rejection |
| `ecarsi.warm_pool` | `state` `backend` `worker` `allocation` `provision` | requests and receipts, HQ adapter, worker, Slurm probe, `add-worker` |
| | `reservation` `measure` | reservations, half-hourly `measured.json`; the pool names no operation: `state.operator_ceiling` applies only the online `ceilings` of `pool/config.json` |
| `ecarsi.stages` | `organize` `persample` `crosssample` `zoomin` | host programs: compute, validate, publish; they never import each other (`tests/test_layers.py`) |
| | `common` | what the programs share: sealed bundles and artifacts, figures for the model (`png_url`), the DEG comparisons; pinned with every program that imports it |
| | `organize_execute` `upstream` `h5ad` `inclusion` `osp_worker` `osp_contract` | organize and per-sample helpers: ECA-PP products, the organized units, OSP calls |
| | `ledger` `release_state` `archive` | the cell ledger, the atomic release, the work-tree archive |
| | `release` | dataset release (ledger, review, UMAP data) |
| | `contract` | shared model contract: tools without parameter lists, `deg_lookup` thresholds, lenient JSON, checklists |
| | `evidence` `execution` | execution plans on the pool: evidence batch reads, single-tool plans |
| | `resources` | what each operation and tool asks of a worker: measured memory ceilings (`size`; no CPU caps since 2026-12-05), memory by cells, artifact, upstream peak or DEG buffers; applied where a request is built (`tests/test_layers.py`: the pool names no operation) |
| `ecarsi` | `files` | durable JSON records every part hands over: `save`, `lock`, `immutable`, `reference` / `verified` |
| | `observatory` (+ `.html`) | control-plane page, timeline, `status` and `tokens` reports |
| | `round_policy` | round stopping rules and `loop_control.json` |
| | `contracts` | fields of the JSON files two subsystems share, checked by writer and reader ([0014](../decisions/0014-boundaries-are-tested.md)) |
| | `degraded` | records of steps that failed without failing the run ([0013](../decisions/0013-degraded-results-are-recorded.md)) |
| | `prompts/` | prompts and checklists of the agent sessions |

## Entry points

```bash
python -m ecarsi.control.temporal --root <control> --postgres-bin … --temporal-dir … --schema-dir … --bind <ip>
python -m ecarsi.warm_pool --root <pool> hq-server --host <node>          # HyperQueue server, apart from the scheduler
python -m ecarsi.warm_pool --root <pool> scheduler --host <node>          # releases requests to HQ
python -m ecarsi.agent serve <bridge>                                      # model-turn service (the directory is still called bridge)
python -m ecarsi.agent runners <bridge>                                    # resident runners, one per catalog model
python -m ecarsi.control --service-root <control> --task-queue <q> worker  # coordinator (several may run)
python -m ecarsi.control --service-root <control> --task-queue <q> start-dataset|resume-dataset|status-dataset <run_id>
python -m ecarsi serve --control-plane <base> --control-pool-root … --control-bridge-root … --control-temporal-root …   # Periscope
```

`container/control-plane.sh start|stop|restart|status|report|tokens` wraps these commands. Start Periscope from the compute image with `ops/start-periscope.sh` in the deployment directory.

Workers join in one of two ways:

- `container/worker-node.sh` runs as the body of a Slurm job. The job itself is the worker (`warm_pool slurm-worker`).
- Run `python -m ecarsi.warm_pool --root <pool> add-worker <host> --job-id <job>` for an allocation that already exists.

The owner requests the nodes. The system has no autoscaler and no keeper.

## Invariants

- **Pin by content.** Every request lists the program files that it depends on in `inputs` (`stages.program()`). A session records the hash of `agent/session.py` as `adapter_path`. Do not change these files while a session is in flight. Change the contract only when no session is in flight.
- **The request id is the replay key.** A request id that already exists in the pool or the bridge replays the stored content. The system records differences only in `resubmitted.json`.
- **Polling only.** The pool and the bridge use file protocols. The coordinator polls through activities and tolerates about 35 minutes of poll failures. Do not scan the request directories without pacing on the control-plane node. The control-plane node shares the Lustre client with the coordinators.
- **Deployment parameters stay out of the package.** `~/.config/ecarsi/deployment.env`, the dataset specs and the service configs define nodes, images, paths, and concurrency limits ([decision 0011](../decisions/0011-settings-in-one-directory.md)).

## Runtime mechanisms at a glance

| Mechanism | What it does | Code |
|---|---|---|
| HQ priority | Every request receives a native HQ priority. This priority equals the class base (agent 1000, tool 800, work 0) plus 10 × cpus. HQ orders the queue. The system has no hold, drain, or backlog layer. | `warm_pool/backend.py`: `PRIORITY_BASE`, `hq_priority` |
| CPU fallback | A request of more than one CPU offers HQ a second variant: its memory's share of the live workers' CPUs, at least one (0038). HQ takes the whole grant whenever it is free. | `warm_pool/backend.py`: `fallback_cpus`, `jobfile` |
| Feasibility gate | The gate does not submit a request that no live worker can hold. The gate checks cpus, memory, a required GPU, and the worker's remaining time against `time_request_seconds`. The system marks the request as `infeasible: <reason>`. The system retries the request every tick. | `warm_pool/backend.py`: `worker_capacity`, `infeasible` |
| DEG batching | One pool request (`deg-batch`) runs every DEG comparison of a cross-sample stage or a zoom-in lineage on eca-deg (decision 0031; until 0.4.29 up to 8 per request with `max_in_flight_deg` in flight). The request timeout is twice the DEG budget's. | `control/common.py`: `deg_batches`, `run_degs`; `stages/common.py`: `deg_batch` |
| Session restart and skip | A failed agent session restarts once as a new session (`-r2`, same evidence). A second failure skips the sample or lineage. A stage fails when skipped cells exceed 10 % of its input. | `control/coordinator.py`: `run_agent`; `control/common.py`: `SKIPPED_CELL_LIMIT` |
| Continue-as-new | Cross-sample and zoom-in workflows continue as new past 5,000 history events. These workflows carry finished results. | `control/common.py`: `HISTORY_LIMIT`; `control/zoomin.py`, `control/crosssample.py` |
| Resident runners | One process per catalog model keeps many turns in flight in one event loop. The bridge configuration `service.models` lists the models. An empty list disables runners. | `agent/runner.py`, `agent/dispatch.py`: `runner_ready` |
| Pruner | The pruner deletes the pool requests of finished dataset runs. A worker executes this deletion as a pool task. | `container/request-pruner.py`; `warm_pool/state.py`: `prune_list` |
| Pinned-file rule | Pool requests pin their version's stage files. A published version never changes (decision 0019), so queued requests and sessions in flight keep their code; new code is a new version on its own queue. | `stages/__init__.py`: `program` |
| Manual controls | The system reads `<unit>/loop_control.json` at every round boundary: the limits `cap`, `rounds`, `extra_rounds_after_convergence`, `max_removed` and the brakes `brake: round`, `brake: stage`, `brake: step` (the older `pause`, `stop_after_round`, `pause_after_stage` still read). A brake ends the unit workflow with a `PAUSED` non-retryable failure; the command `brake <run_id> --hard` ends a dataset's workflows at once. Resume execution with `resume-dataset` (decision 0022). | `round_policy.py`: `read_control`; `control/dataset.py` |

## History

The control-plane path was developed on the `gen2` branch between 2026-09-14 and 2026-09-17 and merged into `main` on 2026-09-18. Acceptance records and the original design drafts are in [docs/history/](../history/).
