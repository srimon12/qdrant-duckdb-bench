-- Per-arm, per-split metrics for every query with a positive grade.
-- Requires:
--   settings(k INTEGER)                                  one row
--   rankings(arm, split, query_id, doc_id, rank, score)
--   qrels(query_id, doc_id, grade)
-- Discount is log2(rank + 1). Unjudged hits contribute 0. Ideal order breaks
-- grade ties by doc_id. A query with no positive grade has no row.

CREATE OR REPLACE TABLE metrics AS
WITH gained AS (
    SELECT
        r.arm,
        r.split,
        r.query_id,
        r.rank,
        COALESCE(q.grade, 0) AS grade
    FROM rankings AS r
    LEFT JOIN qrels AS q
        ON r.query_id = q.query_id
        AND r.doc_id = q.doc_id
    WHERE r.rank <= (SELECT k FROM settings)
),
dcg AS (
    SELECT
        arm,
        split,
        query_id,
        SUM(grade / log2(rank + 1)) AS dcg
    FROM gained
    GROUP BY arm, split, query_id
),
ideal_ranked AS (
    SELECT
        query_id,
        grade,
        ROW_NUMBER() OVER (
            PARTITION BY query_id
            ORDER BY grade DESC, doc_id
        ) AS rank
    FROM qrels
    WHERE grade > 0
),
idcg AS (
    SELECT
        query_id,
        SUM(grade / log2(rank + 1)) AS idcg
    FROM ideal_ranked
    WHERE rank <= (SELECT k FROM settings)
    GROUP BY query_id
),
relevant AS (
    SELECT query_id, COUNT(*) AS n_relevant
    FROM qrels
    WHERE grade > 0
    GROUP BY query_id
),
hits AS (
    SELECT
        arm,
        split,
        query_id,
        SUM(CASE WHEN grade > 0 THEN 1 ELSE 0 END) AS n_hits,
        MIN(CASE WHEN grade > 0 THEN rank END) AS first_rank
    FROM gained
    GROUP BY arm, split, query_id
)
SELECT
    d.arm,
    d.split,
    d.query_id,
    d.dcg,
    i.idcg,
    d.dcg / i.idcg AS ndcg,
    COALESCE(h.n_hits, 0)::DOUBLE / rel.n_relevant AS recall,
    COALESCE(1.0 / h.first_rank, 0.0) AS mrr
FROM dcg AS d
JOIN idcg AS i USING (query_id)
JOIN relevant AS rel USING (query_id)
LEFT JOIN hits AS h
    ON h.arm = d.arm
    AND h.split = d.split
    AND h.query_id = d.query_id;
