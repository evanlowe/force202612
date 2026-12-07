---
name: contract-structure-extractor
description: Recover contract chapters, clause hierarchy, numbering, appendices and cross-page continuity with page-level provenance.
---
# Contract Structure Extractor

## Input
Consume the project Document IR plus optional Docling semantic/layout JSON. Do not use Markdown as the source of truth.

## Recognize common numbering
- 第一章、第二章；第一节、第二节；第一条、第二条
- 一、二、三；（一）、（二）
- 1.、1.1、1.1.1；（1）、（2）；①、②
- Roman and alphabetic numbering where present

## Output
For every clause retain original label, normalized label, exact raw text, title/body boundaries, parent/child IDs, source pages, bboxes, parser provenance and confidence. Preserve cross-page spans as multiple source references.

## Rules
- Distinguish numbering from dates, amounts, citations and body references.
- Never renumber or rewrite a source clause.
- Do not infer missing text or force ambiguous hierarchy. Keep candidates and require review.
- Compare clause sequence to page text to detect omission or duplication.
- Layout/semantic recovery must not modify the fidelity page renders.
