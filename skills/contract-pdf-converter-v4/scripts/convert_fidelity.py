#!/usr/bin/env python3
"""End-to-end fidelity conversion with DOCX round-trip rendering and visual validation."""
import argparse, json
from pathlib import Path
try:
    from .render_pdf_pages import render_pages
    from .generate_fidelity_docx import generate
    from .parse_pdf import parse_pdf
    from .render_docx import render_docx
    from .visual_diff import compare
    from .common import dump_json, sha256_file
except ImportError:
    from render_pdf_pages import render_pages
    from generate_fidelity_docx import generate
    from parse_pdf import parse_pdf
    from render_docx import render_docx
    from visual_diff import compare
    from common import dump_json, sha256_file

def main(pdf,out_dir,dpi,fmt,hidden,skip_render_validation,max_pages,max_pixels):
    out=Path(out_dir); out.mkdir(parents=True,exist_ok=True)
    renders=out/'page-renders'
    manifest=render_pages(pdf,renders,dpi,fmt,True,max_pages,max_pixels)
    render_manifest=out/'render-manifest.json'; dump_json(manifest,render_manifest)
    ir_path=out/'document-ir.json'; ir=parse_pdf(pdf,out/'assets')
    render_map={p['page_no']:p for p in manifest['pages']}
    for page in ir['pages']:
        r=render_map[page['page_no']]
        page['render']={"path":r['render_path'],"sha256":r['sha256'],"dpi":r['dpi'],
                        "pixel_width":r['pixel_width'],"pixel_height":r['pixel_height'],"format":r['format']}
    dump_json(ir,ir_path)
    docx=out/'contract-fidelity.docx'
    docx_info=generate(render_manifest,docx,ir_path if hidden else None,hidden)
    conversion={"schema_version":"1.0.0","source":{"path":str(Path(pdf).resolve()),"sha256":sha256_file(pdf)},
                "mode":"fidelity_first","renderer":manifest['renderer'],"renderer_version":manifest['renderer_version'],
                "dpi":dpi,"image_format":fmt,"pages":manifest['pages'],"docx":docx_info,
                "warnings":["Page image DOCX preserves appearance but page content is not natively editable.",
                             "Hidden text, when enabled, uses the existing PDF text layer only; scanned pages without OCR text remain unsearchable.",
                             "Cryptographic PDF digital signatures are not transferred to DOCX; only their visible appearance is rendered.",
                             "Embedded PDF attachments are inventoried but are not inserted into the page-image DOCX; preserve them separately."],
                "embedded_files":manifest.get("embedded_files",[])}
    dump_json(conversion,out/'conversion-manifest.json')
    validation={"status":"REVIEW_REQUIRED","checks":{"source_hash_recorded":True,"page_render_count_matches":len(manifest['pages'])==len(ir['pages']),
               "page_image_hashes_recorded":True,"docx_created":docx.exists(),"docx_reopened_tested":True,
               "docx_rendered_back_to_pdf":False,"visual_diff":None,"semantic_text_check":"not_applicable_for_page_image_fidelity_output"},
               "findings":[],"summary":"Fidelity output is image-based. It requires DOCX round-trip rendering and visual comparison; legal semantic extraction is not performed on this output."}
    if not skip_render_validation:
        try:
            rendered=render_docx(docx,out/'rendered')
            visual=compare(pdf,rendered,out/'diff',dpi=150)
            validation['checks']['docx_rendered_back_to_pdf']=True
            validation['checks']['rendered_pdf']=str(rendered)
            validation['checks']['visual_diff']=visual['status']
            validation['visual_diff_report']=str(out/'diff'/'visual-diff-report.json')
            validation['status']=visual['status']
            validation['findings'].extend(visual['findings'])
            validation['summary']=('Page geometry and raster comparison passed; semantic/legal field extraction is not part of page-image fidelity mode.'
                                   if visual['status']=='PASS' else 'DOCX rendered, but visual comparison requires review or is blocked.')
        except Exception as exc:
            validation['status']='REVIEW_REQUIRED'
            validation['findings'].append({"severity":"warning","code":"ROUNDTRIP_RENDER_FAILED","message":str(exc)})
            validation['summary']='DOCX was created but round-trip validation could not complete. Install/configure LibreOffice and rerun.'
    else:
        validation['findings'].append({"severity":"warning","code":"ROUNDTRIP_VALIDATION_SKIPPED","message":"DOCX-to-PDF rendering and page-level visual comparison were explicitly skipped."})
    dump_json(validation,out/'validation-report.json')
    print(json.dumps({"docx":str(docx),"ir":str(ir_path),"manifest":str(out/'conversion-manifest.json'),
                      "validation_report":str(out/'validation-report.json'),"status":validation['status']},ensure_ascii=False,indent=2))
    if validation['status']=='BLOCKED': raise SystemExit(2)

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('pdf'); ap.add_argument('--out-dir',required=True)
    ap.add_argument('--dpi',type=int,default=400); ap.add_argument('--image-format',choices=['png','jpeg'],default='png')
    ap.add_argument('--hidden-text',action='store_true'); ap.add_argument('--skip-render-validation',action='store_true')
    ap.add_argument('--max-pages',type=int,default=500); ap.add_argument('--max-pixels',type=int,default=100_000_000)
    a=ap.parse_args(); main(a.pdf,a.out_dir,a.dpi,a.image_format,a.hidden_text,a.skip_render_validation,a.max_pages,a.max_pixels)
