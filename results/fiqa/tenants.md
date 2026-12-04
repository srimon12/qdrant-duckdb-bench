# Per-tenant BM25 statistics on FiQA

The retrieval filter is the tenant in both arms. The only change is `params.idf.corpus`, which scopes IDF and average document length to the tenant. The tenant assignment is a keyword taxonomy, not a customer workload.

| Tenant | Docs | Queries | Scored | Relevant | nDCG global | nDCG tenant | Delta | 95% CI |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| retirement | 1,547 | 56 | 56 | 87 | 0.3680 | 0.3780 | +0.0100 | [-0.0212, +0.0370] |
| mortgage | 2,744 | 92 | 92 | 186 | 0.2821 | 0.2639 | -0.0183 | [-0.0394, +0.0059] |
| credit | 3,783 | 79 | 79 | 146 | 0.2401 | 0.2440 | +0.0039 | [-0.0108, +0.0210] |
| tax | 7,869 | 202 | 202 | 315 | 0.3149 | 0.3281 | +0.0131 | [-0.0020, +0.0282] |
| investing | 10,335 | 326 | 326 | 570 | 0.2875 | 0.2792 | -0.0082 | [-0.0185, +0.0011] |
| general | 31,360 | 244 | 244 | 402 | 0.2475 | 0.2523 | +0.0048 | [-0.0057, +0.0155] |

The assignment uses keyword rules in priority order: mortgage, tax, retirement, investing, credit, then general. A document lands in the first matching tenant. The queries are global FiQA queries whose positive qrels fall in the tenant. The qrels are restricted to the tenant.

Read a negative delta as tenant-scoped statistics scoring lower than shard-wide statistics. A positive delta means the global statistics were the distortion. An interval that crosses zero means the split did not separate the two settings.

Build: 57,638 points in 10.1 s, 2.5 KB per point.
