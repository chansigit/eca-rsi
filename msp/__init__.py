"""msp (multi-sample-pipeline): integrate per-sample outputs (Harmony) → multi-resolution Leiden + UMAP →
cluster QC / DEG tables → HTML report; plus the validation and application of inspection and annotation
proposals. eca-rsi's cross-sample stage calls it through ``msp.api`` (decision 0014) and runs the agents in its
own sessions. The standalone command line and agent flows were removed with #28.
"""
