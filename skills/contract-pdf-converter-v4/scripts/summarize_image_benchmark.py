#!/usr/bin/env python3
"""Summarize quality-routing and throughput telemetry for one image-heavy PDF run."""
import argparse, json, statistics
from pathlib import Path

def read_jsonl(p):
    if not p or not Path(p).exists(): return []
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]

def main(manifest_path, ocr_path, vision_path, out):
    manifest=json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    ocr=read_jsonl(ocr_path); vision=read_jsonl(vision_path)
    jobs=manifest.get("jobs",[])
    unique=[j for j in jobs if not j.get("is_duplicate")]
    status=lambda rows: {k:sum(1 for r in rows if r.get("status")==k) for k in ("OK","CACHED","FAILED","DRY_RUN")}
    vision_lat=[r.get("latency_ms",0) for r in vision if r.get("status")=="OK"]
    ocr_batches={}
    for r in ocr:
        key=(r.get("batch_size"),r.get("batch_elapsed_ms"))
        ocr_batches[key]=ocr_batches.get(key,0)+1
    out_obj={
      "schema_version":"1.0.0",
      "source_sha256":manifest.get("source_sha256"),
      "pages":manifest.get("stats",{}).get("page_count"),
      "region_jobs_total_including_aliases":len(jobs),
      "unique_crop_jobs":len(unique),
      "exact_duplicate_ratio":round(sum(1 for j in jobs if j.get("is_duplicate"))/max(len(jobs),1),4),
      "ocr_status":status(ocr),
      "vision_status":status(vision),
      "vision_escalation_ratio":round(len(vision)/max(len(unique),1),4),
      "vision_latency_ms":{"count":len(vision_lat),"p50":round(statistics.median(vision_lat),2) if vision_lat else None,
                            "p95":round(sorted(vision_lat)[int((len(vision_lat)-1)*0.95)],2) if vision_lat else None},
      "ocr_batch_groups":[{"batch_size":k[0],"batch_elapsed_ms":k[1],"result_count":v} for k,v in ocr_batches.items()],
      "peak_crop_pixels":max((j.get("pixel_count",0) for j in unique),default=0),
      "notes":["Compare quality metrics (CER, table cell exact match and critical-field exact match) against human ground truth separately.",
               "Do not interpret a lower VLM escalation ratio as better accuracy without ground-truth evaluation."]
    }
    Path(out).parent.mkdir(parents=True,exist_ok=True)
    Path(out).write_text(json.dumps(out_obj,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(out_obj,ensure_ascii=False,indent=2))

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument("job_manifest"); ap.add_argument("--ocr-results"); ap.add_argument("--vision-results"); ap.add_argument("--out",required=True)
    a=ap.parse_args(); main(a.job_manifest,a.ocr_results,a.vision_results,a.out)
