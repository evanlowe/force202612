---
name: font-auditor
description: Audit fonts used by source PDF and evaluate font substitution risks for editable DOCX reconstruction.
---
# Font Auditor

- Inventory font names, types, encoding, embedded/subset status and usage count.
- Do not copy embedded font programs into DOCX by default; font embedding has licensing implications.
- Use an explicit mapping table for fallback fonts and preserve original font names in IR.
- Flag missing CJK fonts, symbol fonts, subset fonts, vertical text and unusual glyph coverage.
- Compare DOCX rendering under the target Word/LibreOffice environment, not only the authoring host.
