#!/usr/bin/env python3
"""Create a page-faithful DOCX: one rendered source page per Word section."""
import argparse, json
from pathlib import Path
from docx import Document
from docx.shared import Pt
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
try:
    from .common import load_json
except ImportError:
    from common import load_json

def set_zero_margins(section):
    section.top_margin=Pt(0); section.bottom_margin=Pt(0); section.left_margin=Pt(0); section.right_margin=Pt(0)
    section.header_distance=Pt(0); section.footer_distance=Pt(0); section.gutter=Pt(0)


def float_picture_at_page_origin(run):
    """Convert the inline picture to an absolute page-anchored drawing at (0, 0)."""
    inline = run._r.xpath('.//wp:inline')
    if not inline:
        raise RuntimeError('Expected an inline picture drawing')
    drawing = inline[0]
    drawing.tag = qn('wp:anchor')
    for key, value in {
        'distT': '0', 'distB': '0', 'distL': '0', 'distR': '0',
        'simplePos': '0', 'relativeHeight': '0', 'behindDoc': '1',
        'locked': '1', 'layoutInCell': '1', 'allowOverlap': '1'
    }.items():
        drawing.set(key, value)
    simple = OxmlElement('wp:simplePos'); simple.set('x', '0'); simple.set('y', '0')
    pos_h = OxmlElement('wp:positionH'); pos_h.set('relativeFrom', 'page')
    off_h = OxmlElement('wp:posOffset'); off_h.text = '0'; pos_h.append(off_h)
    pos_v = OxmlElement('wp:positionV'); pos_v.set('relativeFrom', 'page')
    off_v = OxmlElement('wp:posOffset'); off_v.text = '0'; pos_v.append(off_v)
    extent = drawing.find(qn('wp:extent'))
    drawing.insert(0, simple)
    drawing.insert(1, pos_h)
    drawing.insert(2, pos_v)
    wrap = OxmlElement('wp:wrapNone')
    extent_index = list(drawing).index(extent)
    drawing.insert(extent_index + 1, wrap)

def set_hidden_searchable_header(section, text):
    section.header.is_linked_to_previous=False
    header=section.header
    p=header.paragraphs[0]
    p.paragraph_format.space_before=Pt(0); p.paragraph_format.space_after=Pt(0)
    p.paragraph_format.line_spacing=Pt(1)
    if text:
        run=p.add_run(text)
        run.font.hidden=True
        run.font.size=Pt(1)
        rpr=run._element.get_or_add_rPr()
        vanish=OxmlElement('w:vanish'); rpr.append(vanish)
        spec=OxmlElement('w:specVanish'); rpr.append(spec)

def generate(render_manifest, out_path, ir_path=None, hidden_text=False):
    manifest=load_json(render_manifest)
    ir=load_json(ir_path) if ir_path else None
    text_by_page={}
    if ir:
        for page in ir.get('pages',[]):
            text_by_page[page['page_no']]='\n'.join(b.get('raw_text',b.get('text','')) for b in page.get('blocks',[]) if b.get('type') not in ('image','table'))
    doc=Document()
    # Remove default first empty paragraph only if we can keep normal document flow; it is not rendered.
    for idx, page in enumerate(manifest['pages']):
        if idx==0:
            section=doc.sections[0]
        else:
            section=doc.add_section(WD_SECTION.NEW_PAGE)
        width_pt=float(page['width_pt']); height_pt=float(page['height_pt'])
        # Word limits page dimensions; refuse silent scaling because it would violate fidelity.
        if width_pt > 1584 or height_pt > 1584:
            raise ValueError(f"Page {page['page_no']} exceeds Word's 22-inch page dimension limit; preserve the original PDF instead of silently scaling.")
        section.page_width=Pt(width_pt); section.page_height=Pt(height_pt)
        set_zero_margins(section)
        if hidden_text:
            set_hidden_searchable_header(section,text_by_page.get(page['page_no'],''))
        p=doc.add_paragraph()
        pf=p.paragraph_format
        pf.space_before=Pt(0); pf.space_after=Pt(0); pf.left_indent=Pt(0); pf.right_indent=Pt(0)
        pf.keep_together=True; pf.keep_with_next=False; pf.widow_control=False
        pf.line_spacing=Pt(1)
        run=p.add_run()
        run.add_picture(str(page['render_path']),width=Pt(width_pt),height=Pt(height_pt))
        float_picture_at_page_origin(run)
    doc.core_properties.title='Contract PDF — Fidelity-preserved DOCX'
    doc.core_properties.subject='Page-image DOCX generated from source PDF; page content is not natively editable.'
    doc.core_properties.comments='Visual fidelity copy. For native Word editing, generate a separate editable reconstruction.'
    Path(out_path).parent.mkdir(parents=True,exist_ok=True)
    doc.save(out_path)
    return {"output":str(Path(out_path).resolve()),"page_count":len(manifest['pages']),"hidden_searchable_text":hidden_text,
            "editability":"page_images_only","visual_strategy":"one_full_page_image_per_word_section"}

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('render_manifest'); ap.add_argument('--out',required=True)
    ap.add_argument('--ir'); ap.add_argument('--hidden-text',action='store_true')
    a=ap.parse_args(); print(json.dumps(generate(a.render_manifest,a.out,a.ir,a.hidden_text),ensure_ascii=False,indent=2))
