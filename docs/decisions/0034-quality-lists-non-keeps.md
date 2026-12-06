# 0034 A quality proposal lists only what the agent does not simply keep

Decided 2026-12-05 by the owner ("同意只报要删除的").

**Context.** Both quality phases asked the agent for a decision on everything: cross-sample a verdict with five test
texts for every cluster, zoom-in a decision for every 2.0 cluster covering each of its type intersections. Over 740
zoom-in sessions of the October-November batches (145.3 model hours), whole quality proposals took 30.7 % of the
model time (median 248 s and 18,230 characters, 12.6 s per 1,000 characters). 95.0 % of the quality decisions were
keeps, 91.2 % of the characters, and 196 of 576 sessions only kept (docs/history/PERF_20261204.md, "Zoom-in: where
the time goes"). Release reads only the non-keeps and the low-confidence keeps. The prompt change made earlier the
same day (one decision per 2.0 cluster that only keeps) left out 24.8 % of the characters; this decision leaves out
the keeps themselves.

**Decision.**
- The agent lists only the entries that are not a plain keep: removals and reassignments at zoom-in, drops and flags
  at cross-sample, and, if it wants them reviewed, keeps of low confidence. An empty list is valid and keeps
  everything. A coarse or mixed cross-sample cluster stays an explicit flag, for zoom-in.
- Zoom-in: a listed 2.0 cluster may name only some of its type intersections; the listed ones must still be present
  and disjoint.
- The code fills in the rest once, right after validation (`zmip.scheduled.validate_quality`;
  `msp.inspect._with_defaults`, `msp.api.fill_inspection_defaults`, called by cross-sample's submission): every
  unlisted 2.0 cluster gets one keep naming all its type clusters, every listed one a keep naming the type clusters
  its decisions leave out; every unlisted cross-sample cluster a keep with verdict `real`. Each has confidence
  `high`, rationale and evidence (cross-sample: the five test texts) `not listed: kept by default`, and
  `"by_default": true`. The accepted proposal is the filled one, so everything after it (the guards of 0017 and
  0025, `small_type_removals`, apply, the ledger, needs_review, release, the reports, hard-case freezing) sees full
  coverage as before. A default keep has high confidence and reaches needs_review only when a guard flags it (a
  type-phase removal of fewer than 10 cells the agent did not drop); its note then gives the guard's evidence.
- Cross-sample also lists a cluster judged other than real (ambiguous, an artifact) even when kept, and one a cell rule
  drops cells from: needs_review's inspect_flag and the ledger's removal reasons read their verdict and confidence.
- Amendments (review of the change, 2026-12-05): an amendment with an empty list amends no entry (archived sessions
  sent `"clusters": []` beside `removal_review` 20 times; it would now keep every cluster), and a zoom-in amendment of
  a 2.0 cluster that leaves out a type cluster the last submission removed, reassigned or kept with low confidence is
  rejected (an amended cluster replaces all its decisions; archived sessions did so 39 times, which full coverage had
  rejected).
- An amendment's draft is the proposal as the agent wrote it, without defaults; an amended entry for a cluster the
  code would have kept is added, and the code fills only what is still left out.

**Consequences.** A quality proposal is as long as what the agent wants changed or reviewed. The evidence rules for a
listed entry do not change. Accepted proposals of earlier versions are complete and still validate. A keep the agent
writes at medium or high confidence is accepted as it stands, without `by_default`.
