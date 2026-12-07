"""What each stage operation and tool asks of a worker: memory rules from input sizes, measured ceilings,
upstream peak. The stage code that builds a request sizes it here before it submits; the pool executes what it is
asked and names no operation (it only applies the operator's online ceilings from pool/config.json and retries an
RSS kill at twice the budget)."""
import math
from pathlib import Path

from ..files import immutable, reference, verified
from ..files import digest, read


# Measured 2026-09-16 over 40,286 succeeded receipts of the 28-tissue Tabula Sapiens batch:
# ceiling = 2 x max peak RSS + 1 GiB, rounded up to 256 MiB. Only operations without
# per-request sizing are listed (the others use MEMORY_RULES through by_rule, from_artifact and
# from_deg_buffers, or from_compute). Fixed stage budgets reserved 7x what ran (1,395 vs 199 GiB-hours) and
# three 24 GiB tool calls filled two nodes. An attempt that still exceeds its ceiling is
# retried at 2x by check_pool, so a larger dataset costs one short failed attempt.
# Re-measured 2026-09-24 over the 09-23/24 journals (peak RSS, MiB): zoom-in.deg n=56k p99 1296 /
# p99.9 2642; cross-sample.deg n=17k p99 2731; deg_lookup / deg_sql / read_evidence max 259 / 259 / 996;
# check_genes max 3715; zoom-in.assemble max 879; zoom-in.apply max 6489. DEG had no ceiling and asked
# 2304-2816 MiB each, so a 64-core node with 118 GiB ran 51 of them, and wide 12 GiB tasks waited
# behind them. A ceiling near p99 costs one retried attempt per hundred; the memory buys the rest.
# Re-measured again 2026-09-24/25 once the 80-120k-cell PanSci organs ran (retry peaks, MiB): zoom-in.deg
# p50 2144 / p90 3472 / max 3672 (190 kills in 4 h at 1536), cross-sample.deg p50 3860 / max 6320,
# check_genes and check_qc_scores max 4374, read_evidence up to 2 GiB. The 3CA-era table below them
# killed 250 attempts in four hours; these are the values the pool ran on from then on.
MEASURED_CEILING_MB = {
    'check_genes': 6144, 'check_qc_scores': 6144, 'read_evidence': 2048, 'deg_sql': 512,
    'deg_lookup': 512, 'list_evidence': 5376, 'annotation_status': 5632, 'type_context': 6400,
    'sample_inventory': 1536, 'submit_quality': 5632, 'submit_decision': 9984,
    'submit_annotation': 4096, 'submit_types': 5632, 'submit_plan': 5632,
    'subcluster': 6144, 'zoom-in.assemble': 1024,
    'cross-sample.assemble': 2560, 'zoom-in.apply': 7168,
    'zoom-in.lineage.prepare': 1536, 'zoom-in.plan.prepare': 1536,
    'cross-sample.type.prepare': 1536, 'cross-sample.quality.prepare': 1536,
    'cross-sample.inclusion.prepare': 1536, 'inspect_source': 5120, 'organize.prepare': 8192,
}


# CPUs: a request asks for its spec's CPUs, uncapped (owner 2026-12-05, "我觉得要放开"; until then zoom-in compute
# and markers got at most 2), and the engines run a thread per CPU of the grant. When the whole grant is not free a
# task may start on its memory's share (warm_pool.backend.fallback_cpus, decision 0038).


# Memory rules (owner 2026-12-06, "由规则决定内存"; docs/history/MEMORY_20261206.md): the peak RSS of every replayed
# request of the TS-clean organs, PBMC68k, the five-organ 411,827-cell input and the 0.4.29 gate run on the new code,
# fitted as fixed MiB + MiB per unit of an input size known when the request is built, so that every measured peak is
# at most 80 % of the rule; rounded up to 256 MiB. The rule sets the request's memory, below or above the spec's
# budget, which these operations no longer read. Cell counts alone miss three-fold: PBMC68k's 67,588 cells
# integrate in 2.0 GiB, TS Blood's 74,916 in 6.5 GiB.
# Units: cells; mib, the MiB of the input file the step loads (per sample: the partition bundle; zoom-in steps but
# compute: the cross-sample annotated.h5ad; partition: organized.h5ad; DEG: the deg_input buffers); p, the sum over
# samples of cells x median genes per cell / 10^6 (round 1's inspected.json).
MEMORY_RULES = {
    'osp.compute': (768, {'cells': 0.033, 'mib': 17}),
    'persample.partition': (768, {'mib': 1.6}),
    'cross-sample.inspect': (512, {}),
    'cross-sample.compute': (1280, {'p': 44}),
    'cross-sample.compute-round': (3584, {'cells': 0.11}),  # later rounds: no sample table, cells only
    'cross-sample.finalize': (1792, {'p': 51}),
    'cross-sample.finalize-round': (7936, {'cells': 0.068}),
    'cross-sample.deg': (512, {'mib': 1.3}),  # was 2 GiB + 4 x buffers, capped at 6-7 GiB: 411k cells were killed
    'zoom-in.deg': (512, {'mib': 1.3}),  # the same eca-deg program
    'zoom-in.compute': (768, {'mib': 6.4}),  # the lineage's subset.h5ad, without counts since dev 1a9ae70
    'zoom-in.prepare': (512, {'mib': 1.4}),
    'zoom-in.markers': (512, {'mib': 1.3}),
    'zoom-in.subset': (768, {'mib': 0.39}),
    'zoom-in.merge': (512, {'mib': 3.1}),
}


# A request that asks for a GPU (compute_backend auto above gpu_min_cells: nearly every compute) holds the CUDA
# context and RAPIDS' libraries in host memory as well: as GPU tasks the small and medium inputs peaked 0.6-1.0 GiB
# above their CPU peaks (gate zoom-in 1,745 against 937 MiB, TS Blood neutrophils 3,368 against 2,344), the largest
# at their CPU peaks. 1,077 MiB were needed to keep every GPU peak at 80 %; rounded up to 256 MiB.
GPU_HOST_MB = 1280


def by_rule(request, rule=None, **size):
    """The request with the memory its rule gives for these input sizes (rule: the operation by default)."""
    fixed, per_unit = MEMORY_RULES[rule or request['operation_id']]
    if set(size) != set(per_unit):
        raise ValueError(f'{rule or request["operation_id"]} is sized from {sorted(per_unit)}')
    fixed += GPU_HOST_MB if request.get('gpu') else 0
    return dict(request, memory_mb=math.ceil((fixed + sum(per_unit[k] * size[k] for k in per_unit)) / 256) * 256)


def size(spec):
    """Cap a request's memory at the measured ceiling of its operation; never raise, never touch
    unknown operations. Every stage request and tool call passes here before it is submitted."""
    memory = min(spec['memory_mb'], MEASURED_CEILING_MB.get(spec.get('operation_id'), spec['memory_mb']))
    return spec if memory == spec['memory_mb'] else dict(spec, memory_mb=memory)


def replayed(request, policy_path, pool_root, kind):
    """A request the pool already holds is replayed as its saved plan; the base digest only guards a
    plan that was never submitted (a resumed stage rebuilds requests from current code: Eye's DEG
    requests differed only by the program hash after the 2026-09-17 cutover)."""
    saved = read(policy_path)
    submitted = (Path(pool_root) / 'requests' / request['request_id'] / 'request.json').exists()
    if saved is not None:
        if not submitted and saved['base_digest'] != digest(request):
            raise ValueError(kind + ' request changed')
        return saved['request']
    return request if submitted else None


def from_compute(request, computed, policy_path, pool_root):
    """Never change an existing request or use another pool's unaccepted estimate."""
    planned = replayed(request, policy_path, pool_root, 'Resource plan base')
    if planned is not None:
        return planned
    optimized = request
    source = Path(computed['path']).resolve()
    try:
        source.relative_to(Path(pool_root).resolve() / 'requests')
    except ValueError:
        return request
    receipt_path = source.parent.parent / 'receipt.json'
    receipt = read(receipt_path, {})
    peak = receipt.get('peak_rss_bytes')
    if (receipt.get('state') == 'succeeded' and type(peak) in (int, float) and math.isfinite(peak) and peak > 0
            and computed in [{k: o[k] for k in ('path', 'sha256')} for o in receipt.get('outputs', [])]):
        verified(computed)
        # Retain headroom for sampled peaks and downstream materialization. This
        # is an upstream-based ceiling reduction, not instantaneous RSS lending.
        memory = max(2048, math.ceil((2 * peak / 2**20 + 1024) / 256) * 256)
        if memory < request['memory_mb']:
            optimized = dict(request, memory_mb=memory,
                             inputs=[*request['inputs'], reference(receipt_path)])
    immutable(policy_path, dict(base_digest=digest(request), request=optimized))
    return optimized


def from_artifact(request, ref, policy_path, pool_root):
    """The memory of a step that loads one artifact whole, by its operation's rule from the artifact's size,
    pinned in policy_path (a resumed stage replays it). A fixed budget cannot follow dataset size: the 4 GiB
    zoom-in preparation killed the two largest tissues while smaller ones peaked near 300 MiB."""
    planned = replayed(request, policy_path, pool_root, 'Artifact resource')
    if planned is not None:
        return planned
    size = Path(ref['path']).stat().st_size / 2**20
    optimized = by_rule(request, mib=size)
    immutable(policy_path, dict(base_digest=digest(request), artifact=ref,
                                artifact_mb=round(size, 1), request=optimized))
    return optimized


def _kept(request, prepared):
    """The spec's memory for a DEG input the rule below does not trust; a budget that leaves its memory to the rules
    (decision 0037, RULED_BUDGETS) gets the rule on the bundle's DEG files instead."""
    if 'memory_mb' in request:
        return request
    files = [ref for name, ref in verified(prepared).get('files', {}).items() if name.startswith('deg_input/')]
    return by_rule(request, mib=sum(Path(ref['path']).stat().st_size for ref in files) / 2**20)


def from_deg_buffers(request, prepared, policy_path, pool_root):
    """Budget the mapped DEG workspace, not the dataset's counts and graph layers."""
    planned = replayed(request, policy_path, pool_root, 'DEG resource')
    if planned is not None:
        return planned
    source = Path(prepared['path']).resolve()
    try:
        source.relative_to(Path(pool_root).resolve() / 'requests')
    except ValueError:
        return _kept(request, prepared)
    receipt_path = source.parent.parent / 'receipt.json'
    receipt = read(receipt_path, {})
    if (receipt.get('state') != 'succeeded' or request.get('gpu') or
            prepared not in [{k: o[k] for k in ('path', 'sha256')} for o in receipt.get('outputs', [])]):
        return _kept(request, prepared)
    bundle = verified(prepared)
    files = {k.removeprefix('deg_input/'): v for k, v in bundle.get('files', {}).items() if k.startswith('deg_input/')}
    if set(files) not in ({'metadata.h5ad', 'matrix.npy'}, {'metadata.h5ad', 'data.npy', 'indices.npy', 'indptr.npy'}):
        return _kept(request, prepared)  # unknown input layouts
    sizes = {name: Path(ref['path']).stat().st_size for name, ref in files.items()}
    # eca-deg maps the buffers and owns one comparison's workspace at a time (MEMORY_RULES)
    optimized = by_rule(request, mib=sum(sizes.values()) / 2**20)
    immutable(policy_path, dict(base_digest=digest(request), input=prepared, buffer_bytes=sizes, request=optimized))
    return optimized
