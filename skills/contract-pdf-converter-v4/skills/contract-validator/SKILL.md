---
name: contract-validator
description: Verify legal text sequence, critical fields, clause hierarchy, table cell content and source traceability.
---
# Contract Validator

- Compare source and output text with sequence-aware edit distance / CER, not character-set overlap.
- Compare critical fields exactly: parties, tax/registration IDs if requested, amount, currency, percentages, dates, payment milestones, liability caps, termination, governing law, dispute venue and attachment names.
- Compare clause labels and hierarchy; missing or duplicated clauses are critical.
- Compare every table cell, row/column count and merged-cell topology.
- Confirm signatures/stamps and appendices are present in the fidelity render and preserved as assets in editable mode.
- Every finding must include source page, bbox where known, expected text, observed text and severity.
- Critical mismatch = BLOCKED. Ambiguous OCR = REVIEW_REQUIRED, never silently accepted.
