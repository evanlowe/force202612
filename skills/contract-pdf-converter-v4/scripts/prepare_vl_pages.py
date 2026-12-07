#!/usr/bin/env python3
"""Collapse routed regions into one bounded, full-page precision job per page."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import fitz


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def adaptive_dpi(page_rect, requested_dpi, max_side, max_pixels):
    max_dim_pt = max(page_rect.width, page_rect.height)
    by_side = 72.0 * max_side / max(max_dim_pt, 1.0)
    by_pixels = 72.0 * math.sqrt(max_pixels / max(page_rect.width * page_rect.height, 1.0))
    return max(1.0, min(float(requested_dpi), by_side, by_pixels))


def main(pdf_path, manifest_path, routed_path, out_dir, out_jsonl, dpi,
         max_side=4200, max_pixels=16_000_000):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    routed = [json.loads(line) for line in Path(routed_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    by_page = {}
    for job in routed:
        if not job.get("page_no"):
            continue
        page_no = int(job["page_no"])
        entry = by_page.setdefault(page_no, {"reasons": set(), "source_region_jobs": [], "priority": 0})
        entry["reasons"].update(job.get("vision_route_reasons", []))
        entry["source_region_jobs"].append(job.get("job_id"))
        entry["priority"] = max(entry["priority"], int(job.get("priority", 0)))

    out = Path(out_dir)
    pages_dir = out / "vl-page-images"
    pages_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    page_metadata = {int(p["page_no"]): p for p in manifest.get("pages", [])}
    rows = []
    for page_no in sorted(by_page):
        if page_no < 1 or page_no > len(doc):
            continue
        page = doc[page_no - 1]
        actual_dpi = adaptive_dpi(page.rect, dpi, max_side, max_pixels)
        scale = actual_dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
        image_bytes = pix.tobytes("png")
        digest = sha256(image_bytes)
        image_path = pages_dir / f"page-{page_no:05d}-{digest[:12]}.png"
        if not image_path.exists():
            image_path.write_bytes(image_bytes)
        meta = page_metadata.get(page_no, {})
        reasons = sorted(by_page[page_no]["reasons"])
        rows.append({
            "job_id": f"vl-page-{page_no:05d}-{digest[:10]}",
            "job_type": "page",
            "task_type": "page_precision",
            "cache_key": digest,
            "source_sha256": manifest.get("source_sha256"),
            "page_no": page_no,
            "source_bbox_pt": [0.0, 0.0, round(page.rect.width, 3), round(page.rect.height, 3)],
            "page_width_pt": round(page.rect.width, 3),
            "page_height_pt": round(page.rect.height, 3),
            "rotation": page.rotation,
            "crop_path": str(image_path.resolve()),
            "pixel_width": pix.width, "pixel_height": pix.height,
            "pixel_count": pix.width * pix.height,
            "effective_dpi": round(actual_dpi, 1),
            "role_hint": "full_page_contract_page",
            "priority": by_page[page_no]["priority"],
            "vision_route_reasons": reasons,
            "source_region_job_ids": sorted(set(by_page[page_no]["source_region_jobs"])),
            "native_text_chars": meta.get("native_text_chars"),
            "full_page_scan": meta.get("full_page_scan"),
            "page_processing_mode": meta.get("page_processing_mode"),
        })

    Path(out_jsonl).parent.mkdir(parents=True, exist_ok=True)
    Path(out_jsonl).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    result = {
        "pdf": str(Path(pdf_path).resolve()), "pages_selected": len(rows),
        "routed_regions": len(routed), "page_dpi_requested": dpi,
        "max_side": max_side, "max_pixels": max_pixels, "page_jobs": rows,
        "stats": {
            "region_to_page_compression_ratio": round(len(routed) / max(len(rows), 1), 3),
            "effective_dpi_min": min((r["effective_dpi"] for r in rows), default=None),
            "effective_dpi_max": max((r["effective_dpi"] for r in rows), default=None),
            "total_page_pixels": sum(r["pixel_count"] for r in rows),
        },
    }
    Path(out_dir, "vl-page-manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"pages_selected": len(rows), "routed_regions": len(routed),
                      "region_to_page_compression_ratio": result["stats"]["region_to_page_compression_ratio"],
                      "effective_dpi_range": [result["stats"]["effective_dpi_min"], result["stats"]["effective_dpi_max"]],
                      "output": out_jsonl}, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf")
    ap.add_argument("job_manifest")
    ap.add_argument("routed_regions")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--max-side", type=int, default=4200)
    ap.add_argument("--max-pixels", type=int, default=16_000_000)
    args = ap.parse_args()
    if args.dpi < 120:
        ap.error("--dpi must be >= 120")
    main(args.pdf, args.job_manifest, args.routed_regions, args.out_dir,
         args.out, args.dpi, args.max_side, args.max_pixels)
