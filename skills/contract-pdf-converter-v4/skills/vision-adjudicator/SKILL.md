---
name: vision-adjudicator
description: Optional generic multimodal fallback for a small set of unresolved contract page/region issues after local OCR and PaddleOCR-VL page parsing.
---
# Generic Vision Adjudicator (Fallback)

## When to invoke
Use only when the page-level PaddleOCR-VL result remains ambiguous, an unusual visual element is unsupported, or an independently approved model is required to adjudicate a narrowly scoped crop.

## Scheduling
- Do not use as the primary parser for every embedded image.
- Prefer one page-level request when surrounding context is needed; use a targeted high-resolution crop only to resolve a specific ambiguous span from that page. Keep 2–8 bounded page/crop requests in flight.
- Apply RPM/QPS backpressure, timeout, retries, jitter and Retry-After handling.
- Cache by crop SHA-256 + model/version + prompt version + image detail settings.
- Persist every result immediately and allow restart/resume.
- Never create a single contact sheet for dense legal transcription.

## Prompt rules
Request exact transcription and per-element normalized coordinates. Require uncertain spans. Never repair legal wording or infer unreadable figures.

## Privacy
Remote inference is disabled by default. Require explicit approval and an approved endpoint before sending any contract crop outside the private environment.
