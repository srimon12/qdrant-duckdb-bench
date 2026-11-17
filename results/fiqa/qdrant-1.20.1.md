# Qdrant 1.20.1 build and batch probes

Same machine. Synthetic vectors. These answer release claims, not the FiQA table.

## PiPNN

100,000 x 768, a 100k-vector graph build, 3 runs per method. Flag: {'pipnn_on': True, 'pipnn_off': False}. The graph build starts after a deliberate `indexing_threshold` drop, so the graph has no old graph to heal.

| Build | Run | Prebuild | Graph build | Total | Method | Recall@10 | Bytes/point |
| --- | --- | --- | --- | --- | --- | --- | --- |
| pipnn_on | 1 | 39.9 s | 4.49 s | 44.4 s | PiPNN | 11.0% | 7.6 KB |
| pipnn_on | 2 | 39.8 s | 5.48 s | 45.3 s | PiPNN | 12.0% | 7.0 KB |
| pipnn_on | 3 | 39.7 s | 4.52 s | 44.2 s | PiPNN | 13.4% | 7.6 KB |
| pipnn_off | 1 | 39.6 s | 59.72 s | 99.3 s | HNSW | 10.6% | 7.0 KB |
| pipnn_off | 2 | 39.9 s | 37.73 s | 77.7 s | HNSW | 14.0% | 7.0 KB |
| pipnn_off | 3 | 39.9 s | 57.24 s | 97.2 s | HNSW | 10.4% | 7.0 KB |

Median graph build: PiPNN 4.52 s, HNSW 57.24 s, ratio 12.68x.

Recall is low in absolute terms because the vectors are random Gaussian. Use it as a relative graph-quality check, not as a retrieval-quality result.

- `pipnn_on`: `2026-11-17T09:14:47.892334Z DEBUG segment::index::hnsw_index::hnsw::build::pipnn_builder: Finish main graph in time 3.742015501s with PiPNN`
- `pipnn_on`: `2026-11-17T09:15:33.697672Z DEBUG segment::index::hnsw_index::hnsw::build::pipnn_builder: Finish main graph in time 4.719537502s with PiPNN`

## Turbo8 and Turbo16

20,000 x 1536. No HNSW build. This is the full synchronous REST upsert path, not an isolated codec benchmark. The vectors are precomputed; the codec is a small fraction of the per-vector cost. The float32 row is the control and the exact top-10 reference.

| Version | Datatype | Upload us/vector | Total | Top-10 vs float32 | Bytes/point |
| --- | --- | --- | --- | --- | --- |
| 1.20.1 | float32 | 721.3 | 14.4 s | 100.0% | 12.2 KB |
| 1.20.1 | float32 | 720.7 | 14.4 s | 100.0% | 12.2 KB |
| 1.20.1 | turbo16 | 738.4 | 14.8 s | 100.0% | 6.1 KB |
| 1.20.1 | turbo16 | 823.5 | 16.5 s | 100.0% | 7.6 KB |
| 1.20.1 | turbo8 | 729.6 | 14.6 s | 98.0% | 4.6 KB |
| 1.20.1 | turbo8 | 724.6 | 14.5 s | 98.0% | 7.7 KB |
| 1.20.0 | float32 | 737.6 | 14.8 s | 100.0% | 9.1 KB |
| 1.20.0 | float32 | 720.1 | 14.4 s | 100.0% | 12.2 KB |
| 1.20.0 | turbo16 | 780.7 | 15.6 s | 100.0% | 6.1 KB |
| 1.20.0 | turbo16 | 769.5 | 15.4 s | 100.0% | 7.6 KB |
| 1.20.0 | turbo8 | 752.8 | 15.1 s | 98.0% | 4.6 KB |
| 1.20.0 | turbo8 | 742.2 | 14.8 s | 98.0% | 4.6 KB |

- 1.20.1 turbo16: median 781.0 us/vector
- 1.20.0 turbo16: median 775.1 us/vector
- 1.20.1 turbo8: median 727.1 us/vector
- 1.20.0 turbo8: median 747.5 us/vector

The PR's 2x codec claim is a single-vector AVX2 microbenchmark. This probe neither confirms nor refutes it. Quote the byte reduction and the top-10 overlap, not the upload wall clock as a codec result.

## Shared filter batch

Not measured. The release's 30k x 6-vector, 1000-result shape was too expensive for this laptop demo and was stopped. No shared-filter claim.

## Skipped, with reasons

- Cold storage: Not measured. Local disk latency is microseconds. The 2 ms storage latency behind the release claim cannot be reproduced honestly on this machine, so a local cold-cache speedup would mislead.
- Shard transfer: Not measured. A single node has no peer. The published 1.6x to 3.8x is at 0.2 ms to 5 ms RTT, and a loopback replicate does not enter that regime.
- Turbo codec: Not measured. The upload probe measures the full synchronous request path, not the codec. The 2x SIMD claim is a single-vector microbenchmark; this repo did not run a Rust codec bench, so it neither confirms nor refutes it.
