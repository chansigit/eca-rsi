"""zmip (zoom-in pipeline): per-lineage refinement of an msp annotation: lineage planning rules, each lineage
re-embedded on its own and scored for foreign-lineage signal, decisions validated and merged back with real
removal. eca-rsi's zoom-in stage calls it through ``zmip.api`` (decision 0014) and runs the agents in its own
sessions. The standalone command line and agent flows were removed with #28.
"""
