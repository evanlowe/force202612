#!/usr/bin/env python3
"""Best-effort editable DOCX reconstruction from the document IR.

This is a separate output from the fidelity page-image DOCX. It is editable and reflowable,
not guaranteed pixel-identical to the source PDF.
"""
import argparse, json
from pathlib import Path
from docx import Document
from docx.shared import Pt
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_LINE_SPACING
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
try:
    from .common import load_json, dump_json
except ImportError:
    from common import load_json, dump_json

FONT_FLAGS_BOLD = 16
FONT_FLAGS_ITALIC = 2

def set_east_asia_font(run, name):
    if not name: return
    run.font.name=name
    rpr=run._element.get_or_add_rPr()
    rfonts=rpr.rFonts
    if rfonts is None:
        rfonts=OxmlElement('w:rFonts'); rpr.insert(0,rfonts)
    rfonts.set(qn('w:eastAsia'),name)
    rfonts.set(qn('w:ascii'),name)
    rfonts.set(qn('w:hAnsi'),name)

def set_cell_text(cell, text, font_name=None, font_size=None):
    cell.text=''
    p=cell.paragraphs[0]
    p.paragraph_format.space_before=Pt(0); p.paragraph_format.space_after=Pt(0)
    r=p.add_run(text or '')
    if font_name: set_east_asia_font(r,font_name)
    if font_size: r.font.size=Pt(font_size)
    cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER

def set_repeat_table_header(row):
    trPr=row._tr.get_or_add_trPr()
    tblHeader=OxmlElement('w:tblHeader'); tblHeader.set(qn('w:val'),'true'); trPr.append(tblHeader)

def add_table(doc, table_obj, page_width):
    rows=table_obj.get('rows',[])
    if not rows: return None
    cols=max((len(r) for r in rows),default=0)
    if cols==0: return None
    table=doc.add_table(rows=len(rows), cols=cols)
    table.style='Table Grid'; table.alignment=WD_TABLE_ALIGNMENT.CENTER
    table.autofit=False
    cell_width=Pt(page_width/max(cols,1))
    for ri,row in enumerate(rows):
        for ci in range(cols):
            cell_obj=row[ci] if ci<len(row) else {"text":""}
            cell=table.cell(ri,ci); cell.width=cell_width
            set_cell_text(cell,cell_obj.get('text',''))
        if ri==0 and table_obj.get('has_header',False): set_repeat_table_header(table.rows[ri])
    # Apply safe merges only when target spans remain within table bounds and have not collided.
    for ri,row in enumerate(rows):
        for ci,cell_obj in enumerate(row):
            rs=int(cell_obj.get('rowspan',1) or 1); cs=int(cell_obj.get('colspan',1) or 1)
            if rs>1 or cs>1:
                r2=min(ri+rs-1,len(rows)-1); c2=min(ci+cs-1,cols-1)
                try: table.cell(ri,ci).merge(table.cell(r2,c2))
                except Exception: pass
    return table

def generate(ir, output, log_path=None):
    doc=Document(); log={"mode":"editable_reconstruction","fidelity_guarantee":False,"blocks":[],"warnings":[]}
    tables_by_page={}
    for t in ir.get('tables',[]): tables_by_page.setdefault(t.get('source_page'),[]).append(t)
    assets={a.get('asset_id'):a for a in ir.get('assets',[])}
    for pi,page in enumerate(ir.get('pages',[])):
        section=doc.sections[0] if pi==0 else doc.add_section(WD_SECTION.NEW_PAGE)
        section.page_width=Pt(float(page.get('width_pt',595)))
        section.page_height=Pt(float(page.get('height_pt',842)))
        section.top_margin=Pt(0); section.bottom_margin=Pt(0); section.left_margin=Pt(0); section.right_margin=Pt(0)
        section.header_distance=Pt(0); section.footer_distance=Pt(0)
        previous_bottom=0.0
        for block in sorted(page.get('blocks',[]),key=lambda x:x.get('reading_order',0)):
            kind=block.get('type','paragraph'); bbox=block.get('bbox') or [0,0,page.get('width_pt',595),20]
            x0,y0,x1,y1=[float(v) for v in bbox]
            if kind=='image':
                asset=assets.get(block.get('asset_id'))
                if asset and asset.get('path') and Path(asset['path']).exists():
                    p=doc.add_paragraph(); p.paragraph_format.left_indent=Pt(max(0,x0));
                    p.paragraph_format.space_before=Pt(max(0,y0-previous_bottom)); p.paragraph_format.space_after=Pt(0)
                    p.add_run().add_picture(asset['path'],width=Pt(max(1,x1-x0)))
                    log['blocks'].append({"block_id":block['block_id'],"result":"image_asset_placed_approximately"})
                    previous_bottom=max(previous_bottom,y1)
                else:
                    log['blocks'].append({"block_id":block['block_id'],"result":"image_asset_missing","review_required":True})
                continue
            if kind=='table':
                tid=block.get('table_id')
                match=next((t for t in tables_by_page.get(page['page_no'],[]) if t.get('table_id')==tid),None)
                if match:
                    add_table(doc,match,float(page.get('width_pt',595)))
                    log['blocks'].append({"block_id":block['block_id'],"result":"native_table_created"})
                else:
                    log['blocks'].append({"block_id":block['block_id'],"result":"table_not_mapped","review_required":True})
                continue
            text=block.get('raw_text',block.get('text',''))
            if not text: continue
            if kind=='title': style='Title'
            elif kind=='heading': style='Heading 1'
            else: style='Normal'
            p=doc.add_paragraph(style=style)
            pf=p.paragraph_format
            pf.left_indent=Pt(max(0,x0)); pf.right_indent=Pt(max(0,float(page.get('width_pt',595))-x1))
            pf.space_before=Pt(max(0,y0-previous_bottom)); pf.space_after=Pt(0)
            lines=block.get('lines',[])
            line_count=max(len(lines),1)
            box_height=max(1.0,y1-y0)
            pf.line_spacing=Pt(max(1.0,box_height/line_count)); pf.line_spacing_rule=WD_LINE_SPACING.EXACTLY
            spans=(block.get('style') or {}).get('spans',[])
            dominant=spans[0] if spans else {}
            font_name=dominant.get('font'); font_size=dominant.get('size_pt')
            flags=int(dominant.get('flags',0) or 0)
            run=p.add_run(text)
            if font_name: set_east_asia_font(run,font_name)
            if font_size: run.font.size=Pt(float(font_size))
            run.bold=bool(flags & FONT_FLAGS_BOLD); run.italic=bool(flags & FONT_FLAGS_ITALIC)
            log['blocks'].append({"block_id":block['block_id'],"result":"native_paragraph_created",
                                  "positioning":"bbox_approximation","source_font":font_name})
            previous_bottom=max(previous_bottom,y1)
        for table in tables_by_page.get(page['page_no'],[]):
            # Tables not associated with an explicit page block are appended and flagged.
            if not any(b.get('table_id')==table.get('table_id') for b in page.get('blocks',[])):
                add_table(doc,table,float(page.get('width_pt',595)))
                log['warnings'].append(f"Table {table.get('table_id')} appended after page blocks; exact position unavailable.")
    doc.core_properties.title='Contract PDF — Editable Reconstruction'
    doc.core_properties.subject='Best-effort native Word reconstruction from PDF IR; visual reflow may occur.'
    Path(output).parent.mkdir(parents=True,exist_ok=True); doc.save(output)
    if log_path: dump_json(log,log_path)
    return log

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('ir'); ap.add_argument('--out',required=True); ap.add_argument('--log')
    a=ap.parse_args(); result=generate(load_json(a.ir),a.out,a.log)
    print(json.dumps({"output":a.out,"block_count":len(result['blocks']),"fidelity_guarantee":False},ensure_ascii=False,indent=2))
