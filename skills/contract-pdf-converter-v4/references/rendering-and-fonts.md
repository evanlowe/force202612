# Rendering and font management

- Render original source pages without preprocessing for the fidelity master.
- Keep MediaBox, CropBox, rotation, actual display width/height and rendered pixel dimensions.
- Use lossless PNG for text, thin table rules, stamps and seals. JPEG quality compression is an explicit size tradeoff.
- 300 DPI is a practical default, 400 DPI for dense/small text, 600 DPI only when needed.
- Preserve font names and exact spans in IR. Do not assume a PDF-embedded font can legally be extracted and embedded into DOCX. Use explicit and tested font substitution for editable reconstruction.
- Pin the renderer and fonts in evaluation environments. Different engines may produce different line breaks even for identical DOCX.
