#!/usr/bin/env python3
"""Compare source PDF and rendered DOCX PDF page images with physical-page tolerance."""
import argparse
from pathlib import Path
import fitz
from PIL import Image, ImageChops, ImageStat
try:
    from .common import dump_json
except ImportError:
    from common import dump_json

def page_image(doc, i, dpi):
    pix=doc[i].get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False, annots=True)
    return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)

def compare(source_pdf, target_pdf, out_dir, dpi=150, mae_limit=3.0, changed_limit=0.03, geometry_tol_pt=0.5):
    out=Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    a=fitz.open(source_pdf); b=fitz.open(target_pdf)
    findings=[]; metrics=[]
    if len(a)!=len(b):
        findings.append({"severity":"critical","code":"PAGE_COUNT_MISMATCH","message":f"Source={len(a)}, output={len(b)}"})
    for i in range(min(len(a),len(b))):
        page_a, page_b = a[i], b[i]
        ia, ib = page_image(a,i,dpi), page_image(b,i,dpi)
        dw=abs(page_a.rect.width-page_b.rect.width); dh=abs(page_a.rect.height-page_b.rect.height)
        geometry_ok=dw<=geometry_tol_pt and dh<=geometry_tol_pt
        same_pixels=ia.size==ib.size
        if not geometry_ok:
            findings.append({"severity":"critical","code":"PAGE_GEOMETRY_MISMATCH","page":i+1,
                             "message":f"Physical delta: width={dw:.3f}pt, height={dh:.3f}pt"})
        # Pixel dimensions can differ by one pixel because PDF rasterizers round fractional page sizes.
        # Normalize to the source pixel grid only when physical dimensions are within tolerance.
        if ia.size != ib.size and geometry_ok:
            ib=ib.resize(ia.size, Image.Resampling.LANCZOS)
        diff=ImageChops.difference(ia,ib)
        stat=ImageStat.Stat(diff)
        mae=sum(stat.mean)/3
        hist=diff.convert('L').point(lambda p:255 if p>10 else 0).histogram()
        changed=sum(hist[1:])/max(ia.width*ia.height,1)
        diff_path=out/f'page-{i+1:04d}-diff.png'; diff.save(diff_path)
        metric={"page":i+1,"source_page_pt":[round(page_a.rect.width,3),round(page_a.rect.height,3)],
                "output_page_pt":[round(page_b.rect.width,3),round(page_b.rect.height,3)],
                "source_pixels":list(ia.size),"output_pixels_before_normalization":list(page_image(b,i,dpi).size),
                "physical_geometry_within_tolerance":geometry_ok,"pixel_dimensions_equal_before_normalization":same_pixels,
                "mae":round(mae,4),"changed_pixel_ratio":round(changed,6),"diff_image":str(diff_path)}
        metrics.append(metric)
        if mae>mae_limit or changed>changed_limit:
            findings.append({"severity":"warning","code":"VISUAL_DRIFT","page":i+1,
                             "message":f"MAE={mae:.3f}; changed-pixel ratio={changed:.5f}"})
    status='PASS' if not findings and len(a)==len(b) else ('BLOCKED' if any(x['severity']=='critical' for x in findings) else 'REVIEW_REQUIRED')
    report={"status":status,"source_page_count":len(a),"output_page_count":len(b),"dpi":dpi,
            "tolerances":{"page_geometry_pt":geometry_tol_pt,"mae":mae_limit,"changed_pixel_ratio":changed_limit},
            "pages":metrics,"findings":findings,
            "summary":"Visual comparison only. It does not verify contract wording, critical fields, or native editability."}
    dump_json(report,out/'visual-diff-report.json')
    return report

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('source_pdf'); ap.add_argument('rendered_docx_pdf'); ap.add_argument('--out-dir',required=True)
    ap.add_argument('--dpi',type=int,default=150); ap.add_argument('--mae-limit',type=float,default=3.0); ap.add_argument('--changed-limit',type=float,default=0.03); ap.add_argument('--geometry-tol-pt',type=float,default=0.5)
    a=ap.parse_args(); r=compare(a.source_pdf,a.rendered_docx_pdf,a.out_dir,a.dpi,a.mae_limit,a.changed_limit,a.geometry_tol_pt); print(r['status'])
