#!/usr/bin/env python3
"""Export Docling's native JSON representation as a complementary layout/semantic artifact."""
import argparse, json
from pathlib import Path
try:
    from .common import dump_json
except ImportError:
    from common import dump_json

def main(source,out):
    try:
        from docling.document_converter import DocumentConverter
    except ImportError as e:
        raise SystemExit("Docling is optional. Install with: pip install 'docling>=2'") from e
    result=DocumentConverter().convert(source)
    payload=result.document.export_to_dict()
    payload['_pipeline_metadata']={"parser":"Docling","purpose":"complementary semantic/layout parser; not the fidelity source of truth"}
    dump_json(payload,out)
    print(f"Wrote Docling JSON to {out}")

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('source'); ap.add_argument('--out',required=True); a=ap.parse_args(); main(a.source,a.out)
