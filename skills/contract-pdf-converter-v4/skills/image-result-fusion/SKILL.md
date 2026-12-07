---
name: image-result-fusion
description: Merge fast OCR region evidence and page-level PaddleOCR-VL parsing, restore PDF coordinates and preserve recognition disagreements for review.
---
# Image Result Fusion

## Procedure
1. Join region OCR outputs by stable region `job_id`.
2. Join precision outputs by `source.job_type=page` and `source.page_no`.
3. Expand exact-dedup aliases while preserving every source occurrence and page bbox.
4. Map crop-local normalized boxes to PDF points; map full-page VLM boxes using the whole-page bbox.
5. Keep page-level PaddleOCR-VL text/blocks separate from region OCR text; page-level parsing can be the primary reading-order transcript but must not erase OCR candidates.
6. Detect duplicates from overlapping tiles using text equality plus bbox overlap.
7. If a routed region's page has no successful precision result, mark that page `REVIEW_REQUIRED`.
8. Retain parser/model version, cache status, source hash, exact page and bbox.

## Critical rule
A disagreement or missing precision result involving party names, amount, currency, date, payment, liability, termination, account number or clause numbering is a hard review gate. Never silently choose a winner using model confidence or majority vote.
