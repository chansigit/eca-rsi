"""OSP (one-sample-pipeline): single-sample scRNA-seq QC → clustering/DEG → self-contained HTML report.

Strictly single-sample: eca-rsi's per-sample stage runs it once per sample through ``osp.api`` (decision 0014);
its agent annotation runs in eca-rsi's own sessions. The standalone command line and agent flow were removed
with #28.
"""
