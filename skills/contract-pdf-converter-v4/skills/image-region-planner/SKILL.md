---
name: image-region-planner
description: Detect, crop, tile, deduplicate, classify and prioritize image-bearing PDF regions for accurate contract OCR without sending every image to a VLM.
---
# Image Region Planner

## Goal
Create the smallest set of useful, source-traceable recognition jobs. Never alter the page-faithful master renders.

## Procedure
1. Inspect each PDF page independently: native text coverage, image rectangles, page dimensions, rotation and image coverage.
2. Use page-first routing for image-dense pages: full-page scans (<40 non-space text chars and >=60% image coverage), pages with >=40% image coverage, pages with >=4 images and >=20% coverage, or pages with >=12 displayed image placements. This creates one page OCR job and preserves global reading order.
3. For sparse hybrid pages, create individual image-region jobs and keep surrounding text context when a crop is small.
4. Deduplicate exact crop bytes by SHA-256. Perceptual deduplication is disabled by default because similar-looking stamps may contain different dates/names.
5. Add safe padding around crops. Preserve source page and PDF-point bbox.
6. Tile oversized sparse-region crops with overlap. Never downscale dense contract regions below the configured legibility target.
7. Produce `image-job-manifest.json` and `image-jobs.jsonl`.

## Rules
- Contact sheets may be used for coarse region classification only, never as the transcription input for small legal text.
- Keep full-page source images for visual fidelity. Recognition crops are derivative artifacts only.
- Repeated logos may reuse the canonical OCR result, but every occurrence must retain its own page/bbox provenance.
- Never tile a page-level job: preserve the full page as the precision model input; cap page pixels by adaptive DPI instead.
- Do not deduplicate near-identical legal images unless human-approved.
- Exclude tiny decorative assets only by a tunable threshold; retain likely stamps/signatures.
