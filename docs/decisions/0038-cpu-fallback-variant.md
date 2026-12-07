# 0038 A multi-CPU task may start on its memory's share of CPUs when its cores are busy

Decided 2026-12-06 by the owner ("可以呀，可加备选", after rejecting a fixed grant by memory share: "我不希望单个任务慢一点").

**Context.** A pool request holds the CPUs it asks for from start to end, and HQ starts it only when that many cores
are free on one worker. The compute engines keep 0.8-1.5 CPUs busy at any grant (docs/history/CPU_GRANTS_20261206.md):
a cross-sample compute takes 49-54 s on 4 CPUs and 74-81 s on 1 (PBMC68k), 114 s and 158 s (Lymph_Node), 387 s and
528 s (411,827 cells), so on a full pool a 4-CPU task can wait longer for its last cores than it would run on one.
A fixed smaller grant makes every task slower even when cores are idle.

**Decision.**
- Every request of more than one CPU is submitted as a job file with two HQ resource variants, the first that fits
  when the task starts wins: its whole grant, then `fallback_cpus` (`ecarsi/warm_pool/backend.py`): its memory's share
  of the live workers' CPUs (memory x CPUs / memory, summed over the workers), at least one. A task whose memory
  already holds its whole grant's share gets no fallback. GPU tasks keep their GPU variants first; the fallback
  follows their CPU variant when the GPU is only preferred.
- The worker accepts a binding of exactly the requested CPUs or the fallback (its count travels in the job's
  environment, `ECA_POOL_FALLBACK_CPUS`) and sets the thread variables to the CPUs it was given; the engines read
  their thread count from the affinity mask. Since 2026-12-06 (owner "这一版就做呗") every pool task, not only these,
  is submitted as a job file; the `hq submit` argument form is gone. A request needs no fallback no worker could hold: the
  infeasible check uses the fallback's CPUs.
- The priority stays class base + 10 x the whole grant (0006).

**Consequences.**
- On an idle pool nothing changes. On a busy one a wide task starts on fewer cores instead of waiting, and runs at
  their speed (the times above); one that starts on the fallback just before its cores free up runs slower than it
  would have.
- Leiden's fast mode (0030) gives labels that depend on the thread count and differ between runs on the same count;
  the grant now also depends on the pool's load. No new kind of variation.
- Checked against HQ v0.27.0 (`tests/test_warm_pool_gpu.py`, opt-in `HQ_TEST_BINARY`): an idle 4-CPU worker gives a
  4-CPU task variant 0 and four cores; with one core held, variant 1 and one core.
