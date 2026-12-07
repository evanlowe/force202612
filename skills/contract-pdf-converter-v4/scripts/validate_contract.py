#!/usr/bin/env python3
"""Sequence-aware text comparison starter. Critical-field checks still require explicit annotations/config."""
import argparse, re
import fitz
from docx import Document
from difflib import SequenceMatcher
try:
    from .common import dump_json
except ImportError:
    from common import dump_json

def norm(s):
    return re.sub(r'\s+','',s or '')

def extract_pdf(path):
    with fitz.open(path) as d: return '\n'.join(p.get_text('text',sort=True) for p in d)

def extract_docx(path):
    d=Document(path); out=[p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows: out.extend(c.text for c in row.cells)
    for section in d.sections:
        out.extend(p.text for p in section.header.paragraphs)
        out.extend(p.text for p in section.footer.paragraphs)
    return '\n'.join(out)

def compare(pdf,docx,out):
    src=norm(extract_pdf(pdf)); dst=norm(extract_docx(docx))
    # SequenceMatcher ratio is an indicator only; character edit distance/CER should be used for scored evaluation.
    ratio=SequenceMatcher(None,src,dst,autojunk=False).ratio()
    status='REVIEW_REQUIRED'
    findings=[]
    if not dst:
        findings.append({"severity":"warning","code":"DOCX_TEXT_LAYER_EMPTY","message":"No extractable text found. This is expected for page-image fidelity DOCX unless hidden-text layer is enabled."})
    elif ratio<0.98:
        findings.append({"severity":"warning","code":"TEXT_SEQUENCE_DIVERGENCE","message":f"Sequence similarity={ratio:.4f}; review source and output text."})
    report={"status":status,"checks":{"source_chars":len(src),"output_chars":len(dst),"sequence_similarity":round(ratio,5),
             "critical_fields_checked":False,"clauses_checked":False,"tables_checked":False,"visual_diff_checked":False},
            "findings":findings,"summary":"Starter sequence comparison only. Critical fields, clauses and table topology require ground-truth annotations. Never treat this as legal-quality approval."}
    dump_json(report,out); return report

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('pdf'); ap.add_argument('docx'); ap.add_argument('--json-out',required=True); a=ap.parse_args()
    print(compare(a.pdf,a.docx,a.json_out)['status'])
