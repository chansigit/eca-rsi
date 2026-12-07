import pytest

from ecarsi.agent.session import reference
from ecarsi.stages.resources import from_compute, from_deg_buffers
from ecarsi.files import save


def test_upstream_budget_is_conservative_pinned_and_keeps_existing_requests(tmp_path):
    pool = tmp_path / 'pool'
    output = pool / 'requests/compute/attempt/outputs/computed.json'
    output.parent.mkdir(parents=True)
    save(output, {'sample': 'S'})
    computed = reference(output)
    receipt = output.parent.parent / 'receipt.json'
    save(receipt, dict(state='succeeded', peak_rss_bytes=2**30, outputs=[computed]))
    request = dict(request_id='tool', memory_mb=12288, inputs=[computed])
    policy = tmp_path / 'resources.json'
    result = from_compute(request, computed, policy, pool)
    assert result['memory_mb'] == 3072  # Twice upstream peak, plus 1 GiB.
    assert reference(receipt) in result['inputs']
    assert from_compute(request, computed, policy, pool) == result
    with pytest.raises(ValueError, match='base request changed'):
        from_compute(dict(request, memory_mb=8192), computed, policy, pool)
    # Once the pool holds the request, a stage rebuilt from newer code replays the saved plan.
    (pool / 'requests/tool').mkdir()
    save(pool / 'requests/tool/request.json', {'spec': result})
    assert from_compute(dict(request, memory_mb=8192), computed, policy, pool) == result
    prior = pool / 'requests/old/request.json'
    prior.parent.mkdir()
    save(prior, {'spec': dict(request, request_id='old')})
    old = dict(request, request_id='old')
    assert from_compute(old, computed, tmp_path / 'old.json', pool) == old
    small = dict(request, request_id='small', memory_mb=2048)
    assert from_compute(small, computed, tmp_path / 'small.json', pool) == small


def test_deg_buffer_budget_requires_accepted_known_inputs_and_is_pinned(tmp_path):
    pool = tmp_path/'pool'
    output = pool/'requests/compute/attempt/outputs/prepared.json'
    output.parent.mkdir(parents=True)
    files = {}
    for name in ('metadata.h5ad','data.npy','indices.npy','indptr.npy'):
        path = output.parent / name
        path.write_bytes(b'fixed-buffer')
        files['deg_input/'+name] = reference(path)
    save(output, dict(files=files))
    prepared = reference(output)
    receipt_path = output.parent.parent/'receipt.json'
    request = dict(request_id='deg', operation_id='cross-sample.deg', memory_mb=12288, inputs=[prepared])
    assert from_deg_buffers(request, prepared, tmp_path/'missing.json', pool) == request
    save(receipt_path, dict(state='succeeded', outputs=[prepared]))
    result = from_deg_buffers(request, prepared, tmp_path/'policy.json', pool)
    assert result['memory_mb'] == 768  # 512 MiB + 1.3 x the buffers
    assert from_deg_buffers(request, prepared, tmp_path/'policy.json', pool) == result
    with pytest.raises(ValueError, match='request changed'):
        from_deg_buffers(dict(request, memory_mb=8192), prepared, tmp_path/'policy.json', pool)
    old = pool / 'requests/old/request.json'
    old.parent.mkdir()
    save(old, {})
    assert from_deg_buffers(dict(request,request_id='old'), prepared, tmp_path/'old.json', pool)['memory_mb'] == 12288
    assert from_deg_buffers(dict(request,gpu={'mode':'preferred'}), prepared, tmp_path/'gpu.json', pool)['memory_mb'] == 12288
    assert from_deg_buffers(dict(request,memory_mb=1024), prepared, tmp_path/'small.json', pool)['memory_mb'] == 768  # the rule, not the spec
    save(output, dict(files={**files,'deg_input/new-format.bin':reference(output.parent/'data.npy')}))
    unknown = reference(output)
    save(receipt_path, dict(state='succeeded', outputs=[unknown]))
    assert from_deg_buffers(request, unknown, tmp_path/'unknown.json', pool) == request
    # a budget without memory (decision 0037) gets the rule on the bundle's DEG files where the spec's would be kept
    ruled = {k: v for k, v in request.items() if k != 'memory_mb'}
    assert from_deg_buffers(ruled, unknown, tmp_path/'unknown-ruled.json', pool)['memory_mb'] == 768
    assert from_deg_buffers(dict(ruled, gpu={'mode': 'preferred'}), unknown, tmp_path/'gpu-ruled.json', pool)['memory_mb'] == 2048


# The tightest measured peaks (MiB) of each memory rule and the input sizes they had (docs/history/MEMORY_20261206.md),
# as CPU tasks and, for compute, as GPU tasks (one RTX 2080 Ti): a rule changed below what ran fails here.
MEASURED = [
    ('osp.compute', None, dict(cells=20_000, mib=723.0), 10_704, False),  # a deep 20k-cell chunk
    ('osp.compute', None, dict(cells=10_645, mib=431.5), 6_450, False),  # TS Bladder
    ('osp.compute', None, dict(cells=531, mib=16.4), 1_412, True),  # the gate's smallest
    ('cross-sample.compute', None, dict(p=1088.0), 38_733, False),  # five organs, 411,827 cells
    ('cross-sample.compute', None, dict(p=273.5), 10_010, False),  # TS Lymph_Node
    ('cross-sample.compute', None, dict(p=35.0), 2_812, True),  # PBMC68k
    ('cross-sample.compute', None, dict(p=1088.0), 38_715, True),
    ('cross-sample.compute-round', None, dict(cells=114_814), 9_047, False),
    ('cross-sample.finalize', None, dict(p=273.5), 12_276, False),  # 0.4.20 receipt
    ('cross-sample.finalize', 'cross-sample.finalize-round', dict(cells=89_209), 11_087, False),  # TS Fat
    ('cross-sample.deg', None, dict(mib=8984.6), 9_467, False),  # 411,827 cells: killed at 6 GiB before
    ('zoom-in.deg', None, dict(mib=2295.0), 2_682, False),
    ('zoom-in.compute', None, dict(mib=1052.6), 5_791, False),  # LN T_NK_ILC, 60,443 cells, subset without counts
    ('zoom-in.compute', None, dict(mib=907.5), 5_037, False),  # TS Fat stromal
    ('zoom-in.compute', None, dict(mib=1052.6), 6_865, True),
    ('zoom-in.compute', None, dict(mib=372.1), 3_368, True),  # TS Blood neutrophils
    ('zoom-in.compute', None, dict(mib=87.4), 1_745, True),  # the gate's chondrocytes
    ('zoom-in.merge', None, dict(mib=4684.4), 11_918, False),
    ('zoom-in.markers', None, dict(mib=4684.4), 5_098, False),
    ('zoom-in.prepare', None, dict(mib=4684.4), 5_474, False),
    ('zoom-in.subset', None, dict(mib=3561.4), 1_613, False),
    ('persample.partition', None, dict(mib=1969.4), 3_033, False),
]


@pytest.mark.parametrize('operation,rule,size,peak,gpu', MEASURED)
def test_memory_rules_leave_a_fifth_above_every_measured_peak(operation, rule, size, peak, gpu):
    from ecarsi.stages.resources import by_rule
    request = dict(operation_id=operation, memory_mb=12288, **({'gpu': {'mode': 'preferred'}} if gpu else {}))
    memory = by_rule(request, rule, **size)['memory_mb']
    assert peak <= 0.8 * memory and memory % 256 == 0


def test_a_memory_rule_sets_the_budget_both_ways_and_names_its_inputs():
    from ecarsi.stages.resources import by_rule
    small = by_rule(dict(operation_id='zoom-in.subset', memory_mb=12288), mib=100)
    assert small['memory_mb'] == 1024  # the spec's 12 GiB is no floor
    assert by_rule(dict(operation_id='cross-sample.deg', memory_mb=6144), mib=8984.6)['memory_mb'] == 12288  # nor a cap
    assert by_rule(dict(operation_id='cross-sample.inspect'))['memory_mb'] == 512
    with pytest.raises(ValueError, match='sized from'):
        by_rule(dict(operation_id='osp.compute', memory_mb=8192), cells=10)
