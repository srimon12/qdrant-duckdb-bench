# Fixture judgments

Six documents, four queries. Grades are editorial. They are not BM25 scores, and they are not a retrieval paper.

`q_alpha_beta` ("alpha beta"): d1 and d2 are the documents that contain both words, grade 3. d3, d5, and d6 contain one of the words, grade 1. d4 contains neither and is unjudged, which the scorer treats as 0.

`q_gamma` ("gamma"): d6 repeats the word, grade 3. d1 contains it once next to other words, grade 2. d5 contains it once, grade 1.

`q_delta` ("delta epsilon"): d4 contains both words, grade 2. d5 contains delta only, grade 1.

`q_absent` ("zzzz"): nothing in the corpus is relevant. nDCG is undefined and the report prints n/a. Both arms should return no hits.

The fixture exists so a rerun can prove the pipeline: both engines index the same strings, both return rankings, and SQL nDCG matches the Python scorer. Quote FiQA, or whatever labeled set comes next, in the blog. Do not quote these grades.
