# DOCX / OOXML implementation notes

- Paragraphs and runs: `word/document.xml`
- Styles: `word/styles.xml`
- Numbering definitions: `word/numbering.xml`
- Section properties: `w:sectPr` in document/body or section-ending paragraphs
- Header/footer parts: `word/header*.xml`, `word/footer*.xml`
- Relationships: `_rels/*.rels`
- Tables: `w:tbl`, rows `w:tr`, cells `w:tc`; merges use `w:gridSpan` and vertical merge properties.
- Page number fields use field codes (for example `PAGE` and `NUMPAGES`).
- Footnotes require a footnotes part and relationships; python-docx does not provide a complete high-level API.
- Floating drawings, text boxes, form fields and tracked changes may require direct OOXML manipulation.

Always reopen and validate generated DOCX with a DOCX parser and render it with LibreOffice or Microsoft Word before release.
