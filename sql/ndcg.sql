-- nDCG for every (arm, query) that has at least one positive grade in qrels
-- and at least one ranked row. Requires tables:
--   settings(k INTEGER)          one row
--   rankings(arm, query_id, doc_id, rank, score)
--   qrels(query_id, doc_id, grade)
-- Discount is log2(rank + 1). Unjudged hits contribute 0. Ideal order breaks
-- grade ties by doc_id so the ideal gain is stable. Ties do not change IDCG
-- when the tied grades are equal.

CREATE OR REPLACE TABLE ndcg AS
WITH gained AS (
    SELECT
        r.arm,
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
        query_id,
        SUM(grade / log2(rank + 1)) AS dcg
    FROM gained
    GROUP BY arm, query_id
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
)
SELECT
    d.arm,
    d.query_id,
    d.dcg,
    i.idcg,
    d.dcg / i.idcg AS ndcg
FROM dcg AS d
JOIN idcg AS i USING (query_id);
