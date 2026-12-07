---
name: ocr-batch-orchestrator
description: Run local OCR/layout parsing in bounded batches with warmed model instances, stable ordering, checkpointing and confidence telemetry.
---
# OCR Batch Orchestrator

## Preferred engine
Use PaddleOCR 3.7 PP-StructureV3 for local text, layout and table paths. Resolve `auto` to GPU only when a CUDA-capable Paddle runtime and visible GPU are both available; otherwise use CPU. CPU uses the S/mobile profile and GPU uses the server profile. Preserve seals/signatures as images rather than loading seal OCR models. Reuse one pipeline instance per worker.

## Batching policy
- Batch OCR jobs by aspect-ratio and pixel-area buckets; enforce both item-count and summed-pixel budgets. Start page batch-size 1 / 6 MP per batch.
- Increase internal text-recognition crop batch size from 8 separately from page/crop batch size.
- Keep one active PP-StructureV3 model instance per worker unless measured memory and throughput justify replicas.
- Disable optional orientation/unwarping stages on clean scans; enable only when detector/metadata warrants them.
- On batch/OOM failure, recursively split only the failed batch until the offending job is isolated; preserve successful siblings.
- Return one structured result per input job in exactly the same order and emit p50/p95 batch latency, pixel counts, retries and cache-hit ratio.
- Exact duplicate aliases must reuse the canonical OCR output; do not send duplicate bytes through the model again.

## Output
Normalize `text`, `elements`, `bbox`, `confidence`, `contains_table`, `contains_stamp_or_signature`, and `needs_human_review`. Retain model/version and raw text evidence, but never persist full engine tensors.

## Failure
Do not silently omit failed images. Emit a failed result with job_id and route it to Vision Model fallback or human review.
