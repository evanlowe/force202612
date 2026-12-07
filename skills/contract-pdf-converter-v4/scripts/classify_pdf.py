#!/usr/bin/env python3
"""Page-level native/scanned/hybrid PDF classifier. Heuristics only; uncertain pages route to review."""
import argparse
from pathlib import Path
import fitz
try:
    from .common import dump_json, sha256_file
except ImportError:
    from common import dump_json, sha256_file

def area_union_approx(rects, page_area):
    # Sum is intentionally conservative/simple; overlapping images may overestimate coverage.
    return min(sum(max(0.0, r.get_area()) for r in rects), page_area)

def classify_page(page):
    rect=page.rect
    page_area=max(rect.width*rect.height,1.0)
    d=page.get_text('dict')
    text_chars=0; text_area=0.0; fonts=set()
    for block in d.get('blocks',[]):
        if block.get('type')==0:
            for line in block.get('lines',[]):
                for span in line.get('spans',[]):
                    t=span.get('text','')
                    text_chars += len(''.join(t.split()))
                    fonts.add(span.get('font',''))
                    bb=span.get('bbox')
                    if bb and len(bb)==4:
                        text_area += max(0,(bb[2]-bb[0]))*max(0,(bb[3]-bb[1]))
    image_rects=[]; image_count=0
    for item in page.get_images(full=True):
        image_count+=1
        try: image_rects.extend(page.get_image_rects(item[0]))
        except Exception: pass
    image_area=area_union_approx(image_rects,page_area)
    text_cov=min(text_area/page_area,1.0)
    image_cov=image_area/page_area
    # A full-page image remains scanned even if a poor OCR layer is present.
    if image_cov>=0.70:
        kind='scanned'
    elif text_chars>=15 and text_cov>=0.008:
        kind='native'
    elif image_cov>=0.10 or text_chars>=10:
        kind='hybrid'
    else:
        kind='unknown'
    return {"page_no":page.number+1,"classification":kind,"text_chars":text_chars,
            "text_area_coverage":round(text_cov,4),"image_area_coverage":round(image_cov,4),
            "image_count":image_count,"rotation":page.rotation,"fonts":sorted(f for f in fonts if f)}

def classify_pdf(path):
    with fitz.open(path) as doc:
        pages=[classify_page(p) for p in doc]
        counts={k:sum(1 for p in pages if p['classification']==k) for k in ('native','scanned','hybrid','unknown')}
        kinds=set(p['classification'] for p in pages)
        if kinds=={'native'}: overall='native'
        elif kinds=={'scanned'}: overall='scanned'
        elif 'unknown' in kinds: overall='uncertain'
        else: overall='hybrid'
        return {"classification":overall,"page_count":len(pages),"page_classifications":counts,
                "source":{"filename":Path(path).name,"sha256":sha256_file(path)},"pages":pages,
                "routing":{"fidelity":["pymupdf_page_render"],
                           "semantic":["pymupdf_text_spans"] + (["docling_layout_table"] if overall!='native' or any(p['image_area_coverage']>0.1 for p in pages) else []),
                           "ocr":[p['page_no'] for p in pages if p['classification'] in ('scanned','hybrid','unknown')]},
                "warnings":["Heuristic page classification; validate OCR and text-layer correctness before semantic reconstruction."]}

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('pdf'); ap.add_argument('--json-out',required=True); a=ap.parse_args()
    out=classify_pdf(a.pdf); dump_json(out,a.json_out); print(out['classification'])
