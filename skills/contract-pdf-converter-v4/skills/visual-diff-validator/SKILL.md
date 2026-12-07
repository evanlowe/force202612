---
name: visual-diff-validator
description: Render generated DOCX to PDF and perform page-level geometry and raster-difference checks against the source PDF.
---
# Visual Diff Validator

1. Render with the same engine and DPI where possible. Record renderer/version and font environment.
2. Compare page count, orientation, physical dimensions, pixel dimensions and per-page raster.
3. Produce per-page MAE, changed-pixel ratio and diff image. Use SSIM only as a supplementary metric, not an acceptance shortcut.
4. For the editable DOCX, report layout drift diagnostically; do not block semantic pass solely for expected reflow.
5. Text, table and legal-field validation runs independently and remains release-blocking for critical mismatches.
