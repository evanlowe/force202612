#!/usr/bin/env python3
"""Render DOCX to PDF with LibreOffice in an isolated user profile."""
import argparse, subprocess, tempfile, shutil
from pathlib import Path

def render_docx(docx_path,out_dir,timeout=300):
    src=Path(docx_path).resolve(); out=Path(out_dir).resolve(); out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='lo-profile-') as prof:
        cmd=['soffice','--headless',f'-env:UserInstallation=file://{prof}','--convert-to','pdf','--outdir',str(out),str(src)]
        proc=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout,check=False)
        target=out/(src.stem+'.pdf')
        if proc.returncode!=0 or not target.exists():
            raise RuntimeError(f'LibreOffice conversion failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}')
    return target

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('docx'); ap.add_argument('--out-dir',required=True); ap.add_argument('--timeout',type=int,default=300)
    a=ap.parse_args(); print(render_docx(a.docx,a.out_dir,a.timeout))
