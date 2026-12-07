---
name: paddleocr-vl-precision
description: Run page-level precision parsing for selected image-heavy contract pages with PaddleOCR-VL 1.6, using bounded page lists and internal element recognition instead of serial per-image model calls.
---
# PaddleOCR-VL Precision Skill

## Purpose
Use PaddleOCR-VL 1.6 as a precision escalation path after local PP-StructureV3 OCR, not as a blanket call for every image in the PDF.

## Execution
1. Consume routed `vision-jobs.jsonl` and aggregate all routed regions from the same source page into one `vl-page-jobs.jsonl` entry.
2. Render the selected source page once at adaptive DPI, with explicit max-side and max-pixel limits. Do not send a large contact sheet or a sequence of unrelated image crops.
3. Exact-deduplicate page image bytes and use a cache key containing page hash, pipeline/model version, backend, device and inference options.
4. Load one `PaddleOCRVL` pipeline per worker process/GPU.
5. Submit bounded lists of full-page paths through `predict_iter(input=paths, use_queues=True)`; this is a list of independent page inputs, not one giant multimodal prompt.
6. Keep layout detection enabled. The complete pipeline detects page elements, performs element-level recognition internally, and restores reading order.
7. Enable seal recognition and OCR in image blocks for contract jobs unless the deployment benchmark shows a regression.
8. For large inputs, stream bounded batches (default 8 pages and 48 MP total input pixels) and checkpoint every page result. Do not retain the entire document's output tensors in memory.
9. Use `vl_rec_max_concurrency` when the VLM component is served by a dedicated internal vLLM/SGLang/FastDeploy endpoint. Start at 4 and tune against server queue depth, p95 latency and VRAM.
10. If a batch fails, recursively bisect only that failed batch; retain successful sibling outputs. Do not downgrade all work to sequential mode.
11. Preserve raw JSON, block labels, block order, source page and page-relative bbox. Normalize block coordinates into page-relative [0,1] coordinates before fusion.

## Routing policy
Escalate:
- missing/failed local OCR;
- low OCR confidence or recognition disagreement;
- tables with complex cell layout;
- seals, stamps and signature regions;
- candidate party names, contract numbers, amounts, percentages, dates, payment schedules, liability and termination clauses;
- text with suspicious OCR substitutions or missing spans.

Do not escalate clean, low-risk body text merely because a page contains an image.

## Performance policy
- Use list input + internal queues; enforce max item count and pixel budget. Start with 8 pages / 48 MP, benchmark 4/8/16 pages and 24/48/72 MP.
- Keep one process/model instance per GPU; do not launch per-image subprocesses.
- For hosted inference, use a private/self-hosted VLM backend and tune max concurrency separately from client batch size.
- Keep OCR cache and recognition cache keyed by source hash, crop hash, pipeline/model version and relevant inference parameters.
- Backpressure when server queue depth or p95 latency crosses configured limits.

## Legal safeguards
PaddleOCR-VL output is a hypothesis, not authoritative contract text. Retain the fast OCR result and compare critical fields. A mismatch in parties, contract number, amounts/currency, dates, percentages, account numbers, payment terms, liability, termination, clause labels or appendix references must set `REVIEW_REQUIRED`; it must never be auto-resolved by majority vote or model confidence alone.
