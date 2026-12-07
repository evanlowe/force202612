#!/usr/bin/env python3
"""Run PP-StructureV3 OCR in bounded, size-aware batches with cache and recovery."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import sqlite3
import time
from pathlib import Path

try:
    from .batching import build_batches, percentile
    from .common import resolve_paddle_device, resolve_ppstructure_profile, sha256_file
except ImportError:
    from batching import build_batches, percentile
    from common import resolve_paddle_device, resolve_ppstructure_profile, sha256_file


def _to_list(value):
    if value is None:
        return []
    if hasattr(value, "tolist"):
        return value.tolist()
    return value if isinstance(value, list) else []


def result_to_json(result):
    if isinstance(result, dict):
        return result
    for attr in ("json", "res", "result"):
        value = getattr(result, attr, None)
        if callable(value):
            value = value()
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                pass
    if hasattr(result, "to_dict"):
        value = result.to_dict()
        if isinstance(value, dict):
            return value
    raise TypeError(f"Cannot serialize PaddleOCR result: {type(result)!r}")


def _box_to_xyxy(box):
    box = _to_list(box)
    while len(box) == 1 and isinstance(box[0], list):
        box = box[0]
    if len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
        return [float(v) for v in box]
    points = [p for p in box if isinstance(p, list) and len(p) >= 2]
    if points:
        xs = [float(p[0]) for p in points]
        ys = [float(p[1]) for p in points]
        return [min(xs), min(ys), max(xs), max(ys)]
    return None


def _add_recognition_group(group, elements, scores_all, source_name):
    if not isinstance(group, dict):
        return []
    texts = _to_list(group.get("rec_texts"))
    scores = _to_list(group.get("rec_scores"))
    boxes = _to_list(group.get("rec_boxes")) or _to_list(group.get("rec_polys")) or _to_list(group.get("dt_polys"))
    added = []
    for idx, text in enumerate(texts):
        text = str(text or "")
        score = scores[idx] if idx < len(scores) else None
        box = _box_to_xyxy(boxes[idx]) if idx < len(boxes) else None
        confidence = float(score) if score is not None else None
        if confidence is not None:
            scores_all.append(confidence)
        if not text.strip():
            continue
        item = {
            "type": "text",
            "text": text,
            "bbox_pixels": box,
            "bbox_norm": None,
            "confidence": confidence,
            "recognition_source": source_name,
        }
        elements.append(item)
        added.append(text)
    return added


def flatten_result(raw, image_width=None, image_height=None):
    """Normalize PP-StructureV3's nested overall_ocr/table/seal result schema.

    PP-StructureV3 keeps ordinary OCR under `overall_ocr_res`; it is not a
    top-level `rec_texts` array. This adapter reads the documented nested shape.
    """
    root = raw.get("res", raw) if isinstance(raw, dict) else {}
    if not isinstance(root, dict):
        root = {}

    elements = []
    scores_all = []
    primary_texts = []
    overall = root.get("overall_ocr_res") or {}
    primary_texts.extend(_add_recognition_group(overall, elements, scores_all, "overall_ocr"))

    # Table cell OCR and seal OCR are separate nested recognition branches.
    table_records = []
    for table_index, table in enumerate(root.get("table_res_list") or []):
        if not isinstance(table, dict):
            continue
        table_ocr = table.get("table_ocr_pred") or {}
        _add_recognition_group(table_ocr, elements, scores_all, "table_cell_ocr")
        table_records.append({
            "table_index": table_index,
            "pred_html": table.get("pred_html", ""),
            "cell_box_list": _to_list(table.get("cell_box_list")),
            "table_ocr_pred": table_ocr,
        })

    seal_texts = []
    for seal_index, seal in enumerate(root.get("seal_res_list") or []):
        if not isinstance(seal, dict):
            continue
        seal_texts.extend(_add_recognition_group(seal, elements, scores_all, "seal_ocr"))

    # Layout blocks provide structure and a fallback transcript when line OCR is absent.
    layout_blocks = []
    for idx, block in enumerate(root.get("parsing_res_list") or []):
        if not isinstance(block, dict):
            continue
        content = block.get("block_content", block.get("text", ""))
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        label = str(block.get("block_label", "unknown")).lower()
        bbox = _box_to_xyxy(block.get("block_bbox"))
        layout_blocks.append({
            "block_id": block.get("block_id", idx),
            "block_order": block.get("block_order", idx),
            "label": label,
            "text": content,
            "bbox_pixels": bbox,
        })

    if not primary_texts:
        # Layout parser may return text/table content even if global OCR was omitted.
        primary_texts = [b["text"] for b in layout_blocks if b.get("text", "").strip()]
    # Preserve order and avoid duplicate text already present in overall OCR.
    unique_texts = []
    seen = set()
    for text in primary_texts:
        key = "".join(str(text).split())
        if key and key not in seen:
            seen.add(key)
            unique_texts.append(str(text))
    text = "\n".join(unique_texts)

    # Normalize all pixel boxes against the exact input crop/page dimensions.
    for item in elements:
        box = item.get("bbox_pixels")
        if box and image_width and image_height:
            item["bbox_norm"] = [
                max(0.0, min(1.0, box[0] / image_width)),
                max(0.0, min(1.0, box[1] / image_height)),
                max(0.0, min(1.0, box[2] / image_width)),
                max(0.0, min(1.0, box[3] / image_height)),
            ]
    for block in layout_blocks:
        box = block.get("bbox_pixels")
        if box and image_width and image_height:
            block["bbox_norm"] = [
                max(0.0, min(1.0, box[0] / image_width)),
                max(0.0, min(1.0, box[1] / image_height)),
                max(0.0, min(1.0, box[2] / image_width)),
                max(0.0, min(1.0, box[3] / image_height)),
            ]

    labels = [b.get("label", "") for b in layout_blocks]
    contains_table = bool(table_records) or any("table" in label for label in labels)
    contains_seal = bool(root.get("seal_res_list")) or any(
        any(token in label for token in ("seal", "stamp", "signature")) for label in labels
    )
    confidence = {
        "min": min(scores_all) if scores_all else None,
        "mean": sum(scores_all) / len(scores_all) if scores_all else None,
        "count": len(scores_all),
    }
    return {
        "text": text,
        "elements": elements,
        "layout_blocks": layout_blocks,
        "tables": table_records,
        "seal_texts": seal_texts,
        "confidence": confidence,
        "contains_table": contains_table,
        "contains_stamp_or_signature": contains_seal,
        "needs_human_review": not bool(text.strip()) or not bool(elements or layout_blocks),
        "raw_schema_keys": sorted(root.keys()),
    }


def cache_init(db_path):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE IF NOT EXISTS ocr_cache(cache_key TEXT PRIMARY KEY,response_json TEXT NOT NULL,created_at REAL NOT NULL)")
    con.commit()
    con.close()


def cache_key(job, device, model_profile, enable_seal, enable_table, rec_batch_size, seal_batch_size, config, engine_version):
    config_hash = sha256_file(config) if config and Path(config).exists() else ""
    raw = "|".join([
        str(job.get("cache_key", "")), "PP-StructureV3", engine_version, device, model_profile,
        str(enable_seal), str(enable_table), str(rec_batch_size), str(seal_batch_size), config_hash,
    ])
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_get(db_path, key):
    con = sqlite3.connect(db_path, timeout=30)
    try:
        row = con.execute("SELECT response_json FROM ocr_cache WHERE cache_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
    finally:
        con.close()


def cache_put(db_path, key, payload):
    con = sqlite3.connect(db_path, timeout=30)
    try:
        con.execute("INSERT OR REPLACE INTO ocr_cache(cache_key,response_json,created_at) VALUES(?,?,?)",
                    (key, json.dumps(payload, ensure_ascii=False,
                                     default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x)), time.time()))
        con.commit()
    finally:
        con.close()


def required_model_names(model_profile, enable_table, enable_seal):
    if model_profile == "cpu-light":
        names = ["PP-DocLayout-S", "PP-OCRv5_mobile_det", "PP-OCRv5_mobile_rec"]
    else:
        names = ["PP-DocLayout_plus-L", "PP-OCRv5_server_det", "PP-OCRv5_server_rec"]
    if enable_table:
        names.extend([
            "PP-LCNet_x1_0_table_cls", "SLANeXt_wired", "SLANet_plus",
            "RT-DETR-L_wired_table_cell_det", "RT-DETR-L_wireless_table_cell_det",
        ])
    if enable_seal:
        names.append("PP-OCRv4_server_seal_det")
    return names


def require_model_cache(model_profile, enable_table, enable_seal, allow_model_download):
    if allow_model_download:
        return
    cache_root = Path(os.getenv("PADDLE_PDX_CACHE_HOME", Path.home() / ".paddlex"))
    model_root = cache_root / "official_models"
    missing = [
        name for name in required_model_names(model_profile, enable_table, enable_seal)
        if not (model_root / name).is_dir()
    ]
    if missing:
        raise SystemExit(
            "BLOCKED: PP-StructureV3 model cache is incomplete at "
            f"{cache_root}. Missing: {', '.join(missing)}. "
            "Mount a populated cache or explicitly pass --allow-model-download."
        )


def _predict_iter(pipeline, paths):
    if hasattr(pipeline, "predict_iter"):
        return list(pipeline.predict_iter(input=paths))
    return list(pipeline.predict(input=paths))


def is_batch_splittable_error(exc):
    """Only bisect likely memory/size/batch-shape errors, not outages/auth failures."""
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    if "outofmemory" in name or "out of memory" in message or "resourceexhausted" in name:
        return True
    markers = ("resource exhausted", "batch too large", "payload too large",
               "image too large", "too many pixels", "maximum image size",
               "batch dimension", "batch shape", "invalid image",
               "unsupported image format", "failed to decode image")
    if any(marker in message for marker in markers):
        return True
    import re
    return bool(re.search(r"returned\s+\d+\s+(?:results|outputs)\s+for\s+\d+\s+inputs", message))


def _infer_with_isolation(pipeline, paths):
    """Try a batch; bisect failed batches to isolate bad/OOM samples."""
    try:
        results = _predict_iter(pipeline, paths)
        if len(results) != len(paths):
            raise RuntimeError(f"model returned {len(results)} results for {len(paths)} inputs")
        return results, [None] * len(paths), 0
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if not is_batch_splittable_error(exc):
            return [None] * len(paths), [error] * len(paths), 0
        if len(paths) == 1:
            return [None], [error], 0
        middle = len(paths) // 2
        left, left_errors, left_splits = _infer_with_isolation(pipeline, paths[:middle])
        right, right_errors, right_splits = _infer_with_isolation(pipeline, paths[middle:])
        return left + right, left_errors + right_errors, left_splits + right_splits + 1


def main(jobs_jsonl, out, batch_size, max_batch_pixels, device, model_profile, config, enable_seal,
         enable_table, rec_batch_size, seal_batch_size, cache_db, allow_model_download=False):
    requested_device = device
    device = resolve_paddle_device(device)
    model_profile = resolve_ppstructure_profile(model_profile, device)
    all_jobs = [json.loads(x) for x in Path(jobs_jsonl).read_text(encoding="utf-8").splitlines() if x.strip()]
    all_jobs = [j for j in all_jobs if not j.get("is_duplicate") and j.get("crop_path")]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    if not all_jobs:
        Path(out).write_text("", encoding="utf-8")
        print(json.dumps({"input_jobs": 0, "processed": 0, "model_loaded": False, "output": out}, indent=2))
        return

    try:
        engine_version = importlib.metadata.version("paddleocr")
    except importlib.metadata.PackageNotFoundError:
        engine_version = "unknown"
    cache_init(cache_db)
    records_by_id = {}
    pending = []
    for job in all_jobs:
        key = cache_key(
            job, device, model_profile, enable_seal, enable_table,
            rec_batch_size, seal_batch_size, config, engine_version,
        )
        cached = cache_get(cache_db, key)
        if cached is not None:
            records_by_id[job["job_id"]] = {
                "job_id": job["job_id"], "cache_key": key, "status": "CACHED", "backend": "PP-StructureV3",
                "source": {k: job.get(k) for k in ("page_no", "source_bbox_pt", "crop_path", "canonical_job_id")},
                "result": cached,
            }
        else:
            pending.append((job, key))

    if pending:
        require_model_cache(model_profile, enable_table, enable_seal, allow_model_download)
        try:
            from paddleocr import PPStructureV3
        except ImportError as exc:
            raise SystemExit("Install PaddleOCR 3.x in a dedicated OCR image; see requirements-ocr.txt") from exc
        kwargs = {
            "device": device,
            "use_table_recognition": enable_table,
            "use_seal_recognition": enable_seal,
            "use_formula_recognition": False,
            "use_chart_recognition": False,
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
            "use_region_detection": False,
            "text_recognition_batch_size": rec_batch_size,
        }
        if model_profile == "cpu-light":
            kwargs.update({
                "layout_detection_model_name": "PP-DocLayout-S",
                "text_detection_model_name": "PP-OCRv5_mobile_det",
                "text_recognition_model_name": "PP-OCRv5_mobile_rec",
            })
        if enable_seal:
            kwargs["seal_text_recognition_batch_size"] = seal_batch_size
        if config:
            kwargs["paddlex_config"] = config
        # One warmed model instance per worker/GPU for the complete PDF job.
        model_init_started = time.time()
        pipeline = PPStructureV3(**kwargs)
        model_init_ms = round((time.time() - model_init_started) * 1000, 2)
        pending_jobs = [j for j, _ in pending]
        key_by_id = {j["job_id"]: k for j, k in pending}
        batches = build_batches(pending_jobs, batch_size, max_batch_pixels, size_buckets=True)
        started = time.time()
        batch_latencies = []
        batch_pixel_counts = []
        splits_total = 0
        failed_total = 0
        with Path(out).open("w", encoding="utf-8") as f:
            for batch_no, batch in enumerate(batches, 1):
                paths = [str(Path(j["crop_path"]).resolve()) for j in batch]
                batch_pixels = sum(int(j.get("pixel_count", 0)) for j in batch)
                t0 = time.time()
                results, errors, splits = _infer_with_isolation(pipeline, paths)
                batch_ms = round((time.time() - t0) * 1000, 2)
                batch_latencies.append(batch_ms)
                batch_pixel_counts.append(batch_pixels)
                splits_total += splits
                for job, result, error in zip(batch, results, errors):
                    if result is None:
                        failed_total += 1
                        record = {
                            "job_id": job["job_id"], "cache_key": key_by_id[job["job_id"]],
                            "status": "FAILED", "backend": "PP-StructureV3", "error": error,
                            "source": {k: job.get(k) for k in ("page_no", "source_bbox_pt", "crop_path", "canonical_job_id")},
                        }
                    else:
                        from PIL import Image
                        raw = result_to_json(result)
                        with Image.open(job["crop_path"]) as image:
                            width, height = image.size
                        normalized = flatten_result(raw, width, height)
                        cache_put(cache_db, key_by_id[job["job_id"]], normalized)
                        record = {
                            "job_id": job["job_id"], "cache_key": key_by_id[job["job_id"]],
                            "status": "OK", "backend": "PP-StructureV3", "engine_version": engine_version,
                            "batch_no": batch_no, "batch_items": len(batch), "batch_pixels": batch_pixels,
                            "batch_elapsed_ms": batch_ms, "batch_isolation_splits": splits,
                            "error_recovered_by_split": splits > 0,
                            "source": {k: job.get(k) for k in ("page_no", "source_bbox_pt", "crop_path", "canonical_job_id")},
                            "result": normalized,
                        }
                    records_by_id[job["job_id"]] = record
                    f.write(json.dumps(record, ensure_ascii=False, default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x)) + "\n")
                    f.flush()
        elapsed = time.time() - started
        print(json.dumps({
            "input_jobs": len(all_jobs), "processed": len(pending), "cache_hits": len(all_jobs) - len(pending),
            "batches": len(batches), "batch_isolation_splits": splits_total, "failed": failed_total,
            "max_batch_items": batch_size, "max_batch_pixels": max_batch_pixels,
            "model_init_ms": model_init_ms,
            "elapsed_seconds": round(elapsed, 2), "images_per_second": round(len(pending) / max(elapsed, 1e-6), 3),
            "cache_hit_ratio": round((len(all_jobs) - len(pending)) / max(len(all_jobs), 1), 4),
            "batch_latency_ms_p50": percentile(batch_latencies, 0.50),
            "batch_latency_ms_p95": percentile(batch_latencies, 0.95),
            "batch_pixel_counts": batch_pixel_counts,
            "requested_device": requested_device, "resolved_device": device,
            "model_profile": model_profile,
            "output": out,
        }, ensure_ascii=False, indent=2))
    else:
        Path(out).write_text("", encoding="utf-8")
        for record in records_by_id.values():
            with Path(out).open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(json.dumps({"input_jobs": len(all_jobs), "processed": 0, "cache_hits": len(all_jobs),
                          "model_loaded": False, "requested_device": requested_device,
                          "resolved_device": device, "model_profile": model_profile,
                          "output": out}, ensure_ascii=False, indent=2))

    # Rewrite in original job order so downstream tools are deterministic.
    with Path(out).open("w", encoding="utf-8") as f:
        for job in all_jobs:
            record = records_by_id.get(job["job_id"])
            if record:
                f.write(json.dumps(record, ensure_ascii=False, default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x)) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("jobs_jsonl")
    ap.add_argument("--out", required=True)
    ap.add_argument("--batch-size", type=int, default=1)
    ap.add_argument("--max-batch-pixels", type=int, default=6_000_000)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--model-profile", default="auto", choices=["auto", "cpu-light", "server"])
    ap.add_argument("--config", default="", help="Optional full PaddleX pipeline YAML")
    ap.add_argument("--text-recognition-batch-size", type=int, default=8)
    ap.add_argument("--seal-recognition-batch-size", type=int, default=4)
    ap.add_argument("--cache-db", default="work/cache/paddleocr.sqlite")
    ap.add_argument("--enable-seal", action="store_true")
    ap.add_argument("--disable-table", action="store_true")
    ap.add_argument("--allow-model-download", action="store_true")
    a = ap.parse_args()
    if a.batch_size < 1 or a.max_batch_pixels < 1:
        ap.error("--batch-size and --max-batch-pixels must be >= 1")
    main(a.jobs_jsonl, a.out, a.batch_size, a.max_batch_pixels, a.device, a.model_profile, a.config,
         a.enable_seal, not a.disable_table, a.text_recognition_batch_size,
         a.seal_recognition_batch_size, a.cache_db, a.allow_model_download)
