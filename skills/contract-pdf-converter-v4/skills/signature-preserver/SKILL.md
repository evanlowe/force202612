---
name: signature-preserver
description: Preserve visible stamps, signatures, seals and annotated sign-off regions from contract PDFs.
---
# Signature Preserver

## Fidelity mode
The whole source page render is the primary preservation mechanism. Include PDF annotations when rendering and record whether annotation appearances were included.

## Editable mode
- Detect likely stamp/signature regions from image objects, annotations, vector paths and user/annotator labels.
- Extract image assets where possible and preserve the original pixel appearance, page, bbox and hash.
- Do not convert stamp text or handwriting into rewritten text.
- Place assets approximately in the editable DOCX and flag their coordinates as approximate unless page-anchored OOXML has passed visual validation.

## Digital signatures
A DOCX image copy does not preserve PDF cryptographic signature bytes, certificate chains, signing timestamps or signature validation state. Retain the original signed PDF as the authoritative signed artifact and report digital-signature preservation as `not_transferred`.
