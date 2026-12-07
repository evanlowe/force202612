# Source rendering versus editability

PDF pages have fixed geometry. DOCX is a flow-based format in which glyph metrics, fonts, table layout algorithms, section properties, printer settings and application versions can change wrapping and pagination.

Generate only the editable DOCX. Keep immutable source page renders as internal OCR input, image-asset evidence and visual-diff references. Never package those page renders as a page-image DOCX fallback.

If native reconstruction is incomplete, return `REVIEW_REQUIRED` with diagnostics and the original PDF. Do not hide missing recognition behind a visually faithful but non-editable Word file.
