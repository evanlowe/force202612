#!/usr/bin/env python3
"""Render immutable source-faithful PDF page images with geometry and hashes."""
import argparse, json
from pathlib import Path
import fitz
try:
    from .common import dump_json, sha256_file
except ImportError:
    from common import dump_json, sha256_file

def render_pages(pdf_path, out_dir, dpi=400, image_format='png', annots=True, max_pages=500, max_pixels=100_000_000):
    out=Path(out_dir); out.mkdir(parents=True,exist_ok=True)
    doc=fitz.open(pdf_path); pages=[]
    embedded_files=[]
    try:
        for idx in range(doc.embfile_count()):
            info=doc.embfile_info(idx)
            embedded_files.append({"index":idx,"filename":info.get("filename"),"ufilename":info.get("ufilename"),
                                   "description":info.get("desc"),"size":info.get("size")})
    except Exception:
        pass
    if len(doc) > max_pages:
        raise ValueError(f"PDF has {len(doc)} pages; configured maximum is {max_pages}")
    for i,page in enumerate(doc, start=1):
        fmt=image_format.lower()
        if fmt not in ('png','jpeg','jpg'):
            raise ValueError('image-format must be png or jpeg')
        estimated_w=int(page.rect.width*dpi/72+0.999)
        estimated_h=int(page.rect.height*dpi/72+0.999)
        if estimated_w*estimated_h > max_pixels:
            raise ValueError(f"Page {i} render estimate {estimated_w}x{estimated_h} exceeds max_pixels={max_pixels}; lower DPI or raise the controlled limit")
        pix=page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False, annots=annots)
        ext='jpg' if fmt in ('jpeg','jpg') else 'png'
        target=out/f'page-{i:04d}.{ext}'
        if ext=='png': pix.save(target)
        else: pix.save(target, jpg_quality=96)
        pages.append({"page_no":i,"width_pt":round(page.rect.width,3),"height_pt":round(page.rect.height,3),
                      "rotation":page.rotation,"mediabox":[round(float(x),3) for x in page.mediabox],
                      "cropbox":[round(float(x),3) for x in page.cropbox],"render_path":str(target),
                      "sha256":sha256_file(target),"dpi":dpi,"pixel_width":pix.width,"pixel_height":pix.height,
                      "format":ext,"annotations_included":bool(annots)})
    return {"schema_version":"1.0.0","source_pdf":str(Path(pdf_path).resolve()),"source_sha256":sha256_file(pdf_path),
            "renderer":"PyMuPDF","renderer_version":fitz.VersionBind,"dpi":dpi,"image_format":image_format,
            "embedded_files":embedded_files,"embedded_file_count":len(embedded_files),"pages":pages}

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('pdf'); ap.add_argument('--out-dir',required=True)
    ap.add_argument('--dpi',type=int,default=400); ap.add_argument('--image-format',choices=['png','jpeg'],default='png')
    ap.add_argument('--no-annotations',action='store_true'); ap.add_argument('--max-pages',type=int,default=500); ap.add_argument('--max-pixels',type=int,default=100_000_000)
    a=ap.parse_args(); result=render_pages(a.pdf,a.out_dir,a.dpi,a.image_format,not a.no_annotations,a.max_pages,a.max_pixels)
    dump_json(result,Path(a.out_dir)/'render-manifest.json'); print(f"Rendered {len(result['pages'])} pages")
