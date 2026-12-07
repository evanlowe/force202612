#!/usr/bin/env python3
"""Run image planning -> local OCR batch -> selective VLM -> coordinate fusion."""
import argparse, json, os, subprocess, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def run(cmd):
    print("+", " ".join(str(x) for x in cmd), flush=True)
    subprocess.run([str(x) for x in cmd], check=True, cwd=ROOT)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf"); ap.add_argument("--out-dir",required=True)
    ap.add_argument("--dpi",type=int,default=300); ap.add_argument("--max-tile-side",type=int,default=1800)
    ap.add_argument("--tile-overlap",type=int,default=144)
    ap.add_argument("--dense-image-count",type=int,default=4)
    ap.add_argument("--dense-image-coverage",type=float,default=0.20)
    ap.add_argument("--max-page-side",type=int,default=3600)
    ap.add_argument("--max-page-pixels",type=int,default=16000000)
    ap.add_argument("--skip-ocr",action="store_true")
    ap.add_argument("--ocr-device",default="auto")
    ap.add_argument("--ocr-model-profile",default="auto",choices=["auto","cpu-light","server"])
    ap.add_argument("--ocr-batch-size",type=int,default=1)
    ap.add_argument("--ocr-max-batch-pixels",type=int,default=6_000_000)
    ap.add_argument("--ocr-text-recognition-batch-size",type=int,default=8)
    ap.add_argument("--ocr-seal-recognition-batch-size",type=int,default=4)
    ap.add_argument("--ocr-config",default="",help="Optional full PaddleX pipeline YAML; omit to use PP-StructureV3 defaults")
    ap.add_argument("--ocr-cache-db",default="work/cache/paddleocr.sqlite")
    ap.add_argument("--allow-model-download",action="store_true")
    ap.add_argument("--enable-seal",action="store_true")
    ap.add_argument("--paddle-vl",action="store_true",
                    help="Escalate routed crops through PaddleOCR-VL 1.6 list-input inference with internal queues")
    ap.add_argument("--paddle-vl-backend",default="local",
                    choices=["local","vllm-server","sglang-server","fastdeploy-server"])
    ap.add_argument("--paddle-vl-server-url",default=os.getenv("PADDLEOCR_VL_SERVER_URL",""))
    ap.add_argument("--paddle-vl-api-model",default=os.getenv("PADDLEOCR_VL_API_MODEL",""))
    ap.add_argument("--paddle-vl-batch-size",type=int,default=8)
    ap.add_argument("--paddle-vl-max-batch-pixels",type=int,default=48000000)
    ap.add_argument("--paddle-vl-page-dpi",type=int,default=300)
    ap.add_argument("--paddle-vl-concurrency",type=int,default=4)
    ap.add_argument("--paddle-vl-cache-db",default="work/cache/paddleocr-vl.sqlite")
    ap.add_argument("--paddle-vl-dry-run",action="store_true",help="Build page jobs and exercise the precision pipeline contract without loading PaddleOCR-VL")
    ap.add_argument("--vision",action="store_true",
                    help="Use generic OpenAI-compatible Vision endpoint instead of PaddleOCR-VL")
    ap.add_argument("--allow-remote",action="store_true")
    ap.add_argument("--vision-endpoint",default=os.getenv("VISION_API_BASE",""))
    ap.add_argument("--vision-model",default=os.getenv("VISION_MODEL",""))
    ap.add_argument("--vision-workers",type=int,default=4); ap.add_argument("--vision-rpm",type=int,default=60)
    ap.add_argument("--vision-max-side",type=int,default=3072)
    ap.add_argument("--ocr-confidence-threshold",type=float,default=0.90)
    a=ap.parse_args()
    if a.vision and a.paddle_vl:
        ap.error("Choose either --paddle-vl or --vision; they are alternative precision backends.")
    if (a.vision or (a.paddle_vl and a.paddle_vl_backend != "local")) and not a.allow_remote:
        ap.error("Remote/inference-server VLM requires --allow-remote. This is an explicit data-egress approval gate.")
    out=Path(a.out_dir).resolve(); out.mkdir(parents=True,exist_ok=True)
    jobs=out/"image-jobs.jsonl"; manifest=out/"image-job-manifest.json"
    ocr=out/"ocr-results.jsonl"; routed=out/"vision-jobs.jsonl"; vision=out/"vision-results.jsonl"
    fused=out/"image-recognition-fused.json"
    run([sys.executable,"scripts/plan_image_jobs.py",a.pdf,"--out-dir",out,"--dpi",a.dpi,
         "--max-side",a.max_tile_side,"--overlap",a.tile_overlap,
         "--dense-image-count",a.dense_image_count,"--dense-coverage",a.dense_image_coverage,
         "--max-page-side",a.max_page_side,"--max-page-pixels",a.max_page_pixels])
    if not a.skip_ocr:
        run([sys.executable,"scripts/paddleocr_batch.py",jobs,"--out",ocr,
             "--device",a.ocr_device,"--model-profile",a.ocr_model_profile,"--cache-db",a.ocr_cache_db,
             "--batch-size",a.ocr_batch_size,"--max-batch-pixels",a.ocr_max_batch_pixels,
             "--text-recognition-batch-size",a.ocr_text_recognition_batch_size,
             "--seal-recognition-batch-size",a.ocr_seal_recognition_batch_size] + (["--config",a.ocr_config] if a.ocr_config else []) + (["--enable-seal"] if a.enable_seal else []) + (["--allow-model-download"] if a.allow_model_download else []))
        run([sys.executable,"scripts/route_uncertain.py",jobs,ocr,"--out",routed,
             "--confidence-threshold",a.ocr_confidence_threshold])
    else:
        # Without local OCR, all unique crops are eligible for the explicitly enabled VLM path.
        Path(routed).write_text(Path(jobs).read_text(encoding="utf-8"),encoding="utf-8")
        Path(ocr).write_text("",encoding="utf-8")
    vision_job_count=sum(1 for line in Path(routed).read_text(encoding="utf-8").splitlines() if line.strip())
    if a.paddle_vl and vision_job_count:
        vl_pages=out/"vl-page-jobs.jsonl"
        run([sys.executable,"scripts/prepare_vl_pages.py",a.pdf,manifest,routed,
             "--out-dir",out,"--out",vl_pages,"--dpi",a.paddle_vl_page_dpi])
        cmd=[sys.executable,"scripts/paddleocr_vl_batch.py",vl_pages,"--out",vision,
             "--batch-size",a.paddle_vl_batch_size,"--max-batch-pixels",a.paddle_vl_max_batch_pixels,
             "--device",a.ocr_device,"--backend",a.paddle_vl_backend,
             "--max-concurrency",a.paddle_vl_concurrency,
             "--cache-db",a.paddle_vl_cache_db]
        if a.paddle_vl_server_url: cmd += ["--server-url",a.paddle_vl_server_url]
        if a.paddle_vl_api_model: cmd += ["--api-model-name",a.paddle_vl_api_model]
        if a.allow_remote: cmd += ["--allow-remote"]
        if a.paddle_vl_dry_run: cmd += ["--dry-run"]
        run(cmd)
    elif a.vision and vision_job_count:
        # Generic VLM fallback also receives one full-page job per selected page,
        # not a long sequence of independent image-crop requests.
        vl_pages=out/"vl-page-jobs.jsonl"
        run([sys.executable,"scripts/prepare_vl_pages.py",a.pdf,manifest,routed,
             "--out-dir",out,"--out",vl_pages,"--dpi",a.paddle_vl_page_dpi,
             "--max-side",a.max_page_side,"--max-pixels",a.max_page_pixels])
        run([sys.executable,"scripts/vision_worker.py",vl_pages,"--out",vision,
             "--endpoint",a.vision_endpoint,"--model",a.vision_model,
             "--max-workers",a.vision_workers,"--max-rpm",a.vision_rpm,
             "--max-side",a.vision_max_side,"--allow-remote"])
    else:
        Path(vision).write_text("",encoding="utf-8")
    run([sys.executable,"scripts/merge_image_results.py",manifest,vision,"--ocr-results",ocr,
         "--routed-jobs",routed,"--out",fused])
    print(json.dumps({"job_manifest":str(manifest),"ocr_results":str(ocr),"vision_jobs":str(routed),
                      "vision_results":str(vision),"fused_results":str(fused),
                      "precision_backend":"paddleocr-vl" if a.paddle_vl else ("generic-vision" if a.vision else "none")},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
