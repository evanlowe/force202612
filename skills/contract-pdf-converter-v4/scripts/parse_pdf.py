#!/usr/bin/env python3
"""Extract source-traceable text/layout blocks. Does not perform OCR or promise semantic reading order."""
import argparse, fitz, uuid, hashlib
from pathlib import Path
try:
    from .common import dump_json, sha256_file
except ImportError:
    from common import dump_json, sha256_file

def rgb_from_int(value):
    return [(value >> 16) & 255, (value >> 8) & 255, value & 255]

def parse_pdf(path, asset_dir=None):
    path = str(path)
    doc = fitz.open(path)
    assets=[]; pages=[]
    asset_root=Path(asset_dir) if asset_dir else None
    if asset_root: asset_root.mkdir(parents=True, exist_ok=True)
    for page in doc:
        raw = page.get_text("dict", sort=False)
        blocks=[]; order=0
        for b in raw.get("blocks", []):
            bbox=[round(float(x),3) for x in b.get("bbox",[])]
            if b.get("type")==0:
                line_objs=[]; block_lines=[]; all_spans=[]
                for line in b.get("lines",[]):
                    line_text=""; spans=[]
                    for s in line.get("spans",[]):
                        st=s.get("text","")
                        line_text += st
                        span={"text":st,"font":s.get("font"),"size_pt":round(float(s.get("size",0)),3),
                              "flags":int(s.get("flags",0)),"color_rgb":rgb_from_int(int(s.get("color",0))),
                              "bbox":[round(float(x),3) for x in s.get("bbox",[])],
                              "origin":[round(float(x),3) for x in s.get("origin",[])]}
                        spans.append(span); all_spans.append(span)
                    if line_text:
                        lb=[round(float(x),3) for x in line.get("bbox",[])]
                        line_objs.append({"text":line_text,"bbox":lb,"spans":spans})
                        block_lines.append(line_text)
                text="\n".join(block_lines)
                if not text.strip(): continue
                order+=1
                fonts=list(dict.fromkeys(s.get("font") for s in all_spans if s.get("font")))
                blocks.append({"block_id":f"p{page.number+1}-b{order}","type":"paragraph","text":text,
                               "raw_text":text,"source_page":page.number+1,"reading_order":order,"bbox":bbox,
                               "lines":line_objs,"style":{"fonts":fonts,"spans":all_spans},
                               "confidence":None,"parser":"PyMuPDF","review_required":False})
            elif b.get("type")==1:
                order+=1
                image_bytes=b.get("image")
                ext=b.get("ext","png")
                aid=f"p{page.number+1}-img{order}"
                item={"asset_id":aid,"kind":"image","source_page":page.number+1,"bbox":bbox}
                if image_bytes and asset_root:
                    out=asset_root/f"{aid}.{ext}"; out.write_bytes(image_bytes)
                    item.update({"path":str(out),"sha256":hashlib.sha256(image_bytes).hexdigest()})
                assets.append(item)
                blocks.append({"block_id":f"p{page.number+1}-b{order}","type":"image","asset_id":aid,"text":"","source_page":page.number+1,
                               "reading_order":order,"bbox":bbox,"style":{"width_px":b.get("width"),"height_px":b.get("height")},
                               "parser":"PyMuPDF","review_required":False})
        font_inventory=[]
        try:
            for f in page.get_fonts(full=True):
                # Do not extract font programs. Store only identifiers and descriptive metadata.
                font_inventory.append({"xref":f[0],"ext":f[1],"type":f[2],"basefont":f[3],"resource_name":f[4],"encoding":f[5]})
        except Exception:
            pass
        drawings=[]
        try:
            for d in page.get_drawings():
                drawings.append({"bbox":[round(float(x),3) for x in d.get("rect",[])],"type":d.get("type"),
                                 "width":d.get("width"),"fill":d.get("fill"),"color":d.get("color"),
                                 "item_count":len(d.get("items",[]))})
        except Exception:
            pass
        annots=[]
        try:
            for a in page.annots() or []:
                annots.append({"type":str(a.type[1]),"bbox":[round(float(x),3) for x in a.rect],"info":a.info})
        except Exception:
            pass
        pages.append({"page_no":page.number+1,"width_pt":round(page.rect.width,3),"height_pt":round(page.rect.height,3),
                      "rotation":page.rotation,"mediabox":[round(float(x),3) for x in page.mediabox],
                      "cropbox":[round(float(x),3) for x in page.cropbox],"blocks":blocks,"font_inventory":font_inventory,"drawings":drawings,"annotations":annots})
    return {"schema_version":"2.0.0","document_id":str(uuid.uuid4()),
            "source":{"filename":Path(path).name,"sha256":sha256_file(path),"mime_type":"application/pdf","pdf_metadata":doc.metadata or {}},
            "coordinate_system":{"unit":"pdf_point","origin":"top_left","page_rotation_applied":True},
            "metadata":{"parser":"PyMuPDF","parser_version":fitz.VersionBind,
                        "limitations":["No OCR in this step.","Text blocks preserve parser order, not guaranteed semantic reading order.","Tables are not reconstructed by this extractor."]},
            "pages":pages,"clauses":[],"tables":[],"assets":assets,"parser_artifacts":[]}

if __name__ == "__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("--out",required=True); ap.add_argument("--asset-dir")
    a=ap.parse_args(); dump_json(parse_pdf(a.pdf,a.asset_dir),a.out); print(f"Wrote {a.out}")
