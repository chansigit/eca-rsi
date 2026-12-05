# 0032 The annotation agents can search the literature

Decided 2026-12-05 by the owner ("我希望文献搜索能够在细胞类型注释和质控步骤里，作为一个tool被Agent使用";
"我也不希望加入太多新模块"; zoom-in needs many small lookups, "尤其是算subcluster和cluster关系时候？ 还有standissect
得出来的碎片需要确定身份查deg归属时候").

**Context.** Annotators look markers and rare cell types up in papers; our agents had only the data. Many sessions run
at once, and NCBI asks for at most one request a second.

**Decision.**
- One read-only tool, `search_literature` (`ecarsi/stages/tools.py`), in the cross-sample type and quality sessions
  and the zoom-in lineage sessions; not in sample inclusion, the zoom-in plan, organize or per-sample. Up to 8 short
  questions per call; per question the 5 best sentences of NCBI LitSense 2.0 (PubMed abstracts and PMC full text,
  reranked), each with its PMID, section and score, cut at 300 characters.
- It runs like every tool, as a pool request, and calls LitSense from the worker; no new component. Under
  `<bridge_root>/literature/` one file lock spaces request starts by 1 s across every worker (a file flock holds
  across nodes on Lustre) and a cache answers a question asked before (case-insensitive).
- A failed request (rate limit, timeout, outage) is retried twice, then the answer is "Literature search is
  unavailable right now; decide from the data." and nothing is cached. 100 questions per session is a runaway guard,
  not a budget.
- The switch is the bridge config: `"literature": false` makes every call answer unavailable at once; a session's
  records do not change (its tool state names only the directory).

**Measured.** One LitSense request takes about 6.8 s and returns 100 sentences; three questions in one call 8.5 s
(their 1 s spaced starts overlap), 4,650 characters; a repeated question 0.00 s.

**Not done.** PubMed E-utilities (abstracts by PMID, 10 requests a second with an NCBI key): dropped by the owner
2026-12-05 ("按照pmid取摘要这个也没啥用啊"). LitSense already returns the sentences that answer the question, and
LitSense needs no key.
