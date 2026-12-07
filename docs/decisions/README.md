# Design decisions

One page per decision that shapes ECA-RSI: what was decided, why, and what it costs. Read these when
something looks strange; most strange things are one of them. New decisions get the next number; a
decision that is replaced keeps its page and says so at the top.

| # | Decision |
|---|---|
| [0001](0001-kernels-compute-agents-decide-host-checks.md) | Kernels compute, agents make narrow decisions, the host checks every decision |
| [0002](0002-stop-on-cell-counts.md) | A unit stops on cell counts only |
| [0003](0003-temporal-for-orchestration.md) | Temporal runs the orchestration |
| [0004](0004-file-protocols.md) | Subsystems talk through request folders on shared storage |
| [0005](0005-pin-programs-by-content.md) | Every request pins its program files by content |
| [0006](0006-hyperqueue-priorities-owner-requested-workers.md) | HyperQueue orders the work; the owner requests the workers |
| [0007](0007-model-turn-service.md) | Model turns run in their own service, not in the compute pool |
| [0008](0008-stateless-coordinators.md) | Four stateless coordinators with two workflow slots each |
| [0009](0009-two-zones.md) | A run has a work tree and a display zone |
| [0010](0010-production-code-is-the-image.md) | Production code is the image snapshot (since 0019: a published version inside the images) |
| [0011](0011-settings-in-one-directory.md) | Every setting in `~/.config/ecarsi`, machine paths only in `deployment.env` |
| [0012](0012-one-execution-path.md) | One execution path: the local path was removed |
| [0013](0013-degraded-results-are-recorded.md) | A step that fails without failing the run leaves a record |
| [0014](0014-boundaries-are-tested.md) | Subsystem boundaries are written down and tested |
| [0015](0015-image-versions-side-by-side.md) | Two image versions side by side (proposed; replaced by 0019) |
| [0016](0016-samples-and-batches-from-eca-pp.md) | Samples and batches come from ECA-PP; big samples run as chunks |
| [0017](0017-stress-population-policy.md) | Stress, dissociation and dying removals follow a policy the code checks |
| [0018](0018-one-repository.md) | One repository: the kernels and the agent harness live in eca-rsi |
| [0019](0019-versions-side-by-side.md) | Code versions run side by side, each execution on the version that started it |
| [0020](0020-shared-gene-sets.md) | One stress panel and one mitochondrial rule, for every species |
| [0021](0021-hard-case-freezing.md) | Hard agent steps are frozen before their evidence is pruned |
| [0022](0022-versions-per-child-workflow-and-brakes.md) | A running dataset moves to the current version at every child workflow; four brakes |
| [0023](0023-doublets-contamination-and-stress-where-they-can-be-judged.md) | Doublets from Scrublet, contamination from decontX, stress within a lineage |
| [0024](0024-zoom-in-stress-rule.md) | Zoom-in removes stress by its own rule; the agent may only keep |
| [0025](0025-removals-need-a-code-check.md) | An agent's removal stands only when a code check supports its reason |
| [0026](0026-osp-agent-only-flags.md) | OSP removes cells only by its QC rules; its agent only flags |
| [0027](0027-brisc-for-embedding-graph-and-doublets.md) | The kernels compute their embedding, graph, clusters and doublet scores with brisc |
| [0028](0028-eca-harmony.md) | Harmony is our own eca-harmony, on the CPU and on a GPU |
| [0029](0029-eca-umap.md) | The UMAP layout is our own eca-umap |
| [0030](0030-eca-leiden.md) | Leiden is our own eca-leiden |
| [0031](0031-eca-deg.md) | The Wilcoxon DEG is our own eca-deg |
| [0032](0032-literature-search.md) | The annotation agents can search the literature |
| [0033](0033-eca-pca.md) | The PCA is our own eca-pca |
| [0034](0034-quality-lists-non-keeps.md) | A quality proposal lists only what the agent does not simply keep |
| [0035](0035-eca-neighbors.md) | The graph's neighbour search is our own eca-neighbors |
| [0036](0036-doublets-scrublet-only.md) | Doublet detection is Scrublet only |
| [0037](0037-memory-rules.md) | Memory rules size the compute steps; the spec's memory is no floor |
| [0038](0038-cpu-fallback-variant.md) | A multi-CPU task may start on its memory's share of CPUs when its cores are busy |
