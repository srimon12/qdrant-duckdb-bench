# Qdrant build and batch probes

Same machine. Synthetic vectors. These answer release claims, not the FiQA table.

## PiPNN

100,000 x 768, a 100k-vector graph build, 3 runs per method. Flag: {'pipnn_on': True, 'pipnn_off': False}. The graph build starts after a deliberate `indexing_threshold` drop, so the graph has no old graph to heal.

| Build | Run | Prebuild | Graph build | Total | Method | Recall@10 | Bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- |
| pipnn_on | 1 | 68.3 s | 4.49 s | 72.8 s | PiPNN | 21.2% | 3.8 KB |
| pipnn_on | 2 | 74.4 s | 5.82 s | 80.3 s | PiPNN | 21.2% | 7.0 KB |
| pipnn_on | 3 | 71.5 s | 5.21 s | 76.7 s | PiPNN | 21.2% | 7.0 KB |
| pipnn_off | 1 | 69.3 s | 96.75 s | 166.0 s | HNSW | 18.2% | 7.0 KB |
| pipnn_off | 2 | 68.0 s | 98.91 s | 166.9 s | HNSW | 21.6% | 7.0 KB |
| pipnn_off | 3 | 72.3 s | 103.72 s | 176.0 s | HNSW | 21.4% | 7.0 KB |

Median graph build: PiPNN 5.21 s, HNSW 98.91 s, ratio 18.98x.

Recall is low in absolute terms because the vectors are random Gaussian. Use it as a relative graph-quality check, not as a retrieval-quality result.

- `pipnn_on`: `2026-12-17T10:45:52.716573Z DEBUG segment::index::hnsw_index::hnsw::build::pipnn_builder: Finish main graph in time 3.527162146s with PiPNN`
- `pipnn_on`: `2026-12-17T10:47:14.164196Z DEBUG segment::index::hnsw_index::hnsw::build::pipnn_builder: Finish main graph in time 4.650933719s with PiPNN`

## Turbo8 and Turbo16

20,000 x 1536. No HNSW build. This is the full synchronous REST upsert path, not an isolated codec benchmark. The vectors are precomputed; the codec is a small fraction of the per-vector cost. The float32 row is the control and the exact top-10 reference.

| Version | Datatype | Upload us/vector | Total | Top-10 vs float32 | Bytes/point |
| --- | --- | --- | --- | --- | --- |
| 1.20.4 | float32 | 1243.3 | 24.9 s | 100.0% | 9.1 KB |
| 1.20.4 | float32 | 1228.7 | 24.6 s | 100.0% | 9.1 KB |
| 1.20.4 | turbo16 | 1235.7 | 24.7 s | 100.0% | 6.1 KB |
| 1.20.4 | turbo16 | 1266.0 | 25.3 s | 100.0% | 6.1 KB |
| 1.20.4 | turbo8 | 1301.8 | 26.0 s | 98.0% | 4.6 KB |
| 1.20.4 | turbo8 | 1304.8 | 26.1 s | 98.0% | 4.6 KB |
| 1.20.0 | float32 | 1288.7 | 25.8 s | 100.0% | 9.1 KB |
| 1.20.0 | float32 | 1257.3 | 25.1 s | 100.0% | 9.1 KB |
| 1.20.0 | turbo16 | 1250.1 | 25.0 s | 100.0% | 6.1 KB |
| 1.20.0 | turbo16 | 1265.4 | 25.3 s | 100.0% | 6.1 KB |
| 1.20.0 | turbo8 | 1268.2 | 25.4 s | 98.0% | 4.6 KB |
| 1.20.0 | turbo8 | 1296.5 | 25.9 s | 98.0% | 4.6 KB |

- 1.20.4 turbo16: median 1250.9 us/vector
- 1.20.0 turbo16: median 1257.7 us/vector
- 1.20.4 turbo8: median 1303.3 us/vector
- 1.20.0 turbo8: median 1282.3 us/vector

The PR's 2x codec claim is a single-vector AVX2 microbenchmark. This probe neither confirms nor refutes it. Quote the byte reduction and the top-10 overlap, not the upload wall clock as a codec result.

## Shared filter batch

Not measured. The release's 30k x 6-vector, 1000-result shape was too expensive for this laptop demo and was stopped. No shared-filter claim.

## Skipped, with reasons

- Cold storage: Not measured. Local disk latency is microseconds. The 2 ms storage latency behind the release claim cannot be reproduced honestly on this machine, so a local cold-cache speedup would mislead.
- Shard transfer: Not measured. A single node has no peer. The published 1.6x to 3.8x is at 0.2 ms to 5 ms RTT, and a loopback replicate does not enter that regime.
- Turbo codec: Not measured. The upload probe measures the full synchronous request path, not the codec. The 2x SIMD claim is a single-vector microbenchmark; this repo did not run a Rust codec bench, so it neither confirms nor refutes it.
