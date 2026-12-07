#!/usr/bin/env python3
"""Batch precision recognition with PaddleOCR-VL 1.6.

Reads page jobs emitted by prepare_vl_pages.py, sends bounded lists of independent
full-page paths through one warmed PaddleOCRVL pipeline, and checkpoints one JSONL
record per page. The complete pipeline performs layout and element-level recognition
inside each page, avoiding both giant multi-image prompts and serial per-crop startups.
"""
import argparse
import json
import os
import time
import hashlib
import sqlite3
import importlib.metadata
from pathlib import Path

try:
    from .batching import build_batches, percentile
    from .common import resolve_paddle_device
except ImportError:
    from batching import build_batches, percentile
    from common import resolve_paddle_device


def result_json(result):
    value = getattr(result, "json", None)
    if callable(value):
        value = value()
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return {"raw_text": value}
    return {}


def _as_list(value):
    if value is None:
        return []
    if hasattr(value, "tolist"):
        value = value.tolist()
    return value if isinstance(value, list) else []


def normalize_vl_result(raw, width, height):
    """Normalize PaddleOCR-VL parsing_res_list to the converter's result shape."""
    root = raw.get("res", raw) if isinstance(raw, dict) else {}
    blocks = root.get("parsing_res_list") or root.get("layout_det_res", {}).get("parsing_res_list") or []
    elements = []
    texts = []
    contains_table = False
    contains_seal = False
    for idx, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        content = block.get("block_content")
        if content is None:
            content = block.get("text", "")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        label = str(block.get("block_label", block.get("label", "unknown"))).lower()
        bbox = _as_list(block.get("block_bbox", block.get("bbox")))
        bbox_norm = None
        while len(bbox) == 1 and isinstance(bbox[0], list):
            bbox = bbox[0]
        if bbox and isinstance(bbox[0], list):
            points = [_as_list(p) for p in bbox if isinstance(p, list) and len(p) >= 2
                      and not isinstance(p[0], list)]
            if points:
                xs = [float(p[0]) for p in points]
                ys = [float(p[1]) for p in points]
                bbox = [min(xs), min(ys), max(xs), max(ys)]
        if len(bbox) == 4 and width > 0 and height > 0:
            x0, y0, x1, y1 = [float(v) for v in bbox]
            bbox_norm = [
                max(0.0, min(1.0, x0 / width)),
                max(0.0, min(1.0, y0 / height)),
                max(0.0, min(1.0, x1 / width)),
                max(0.0, min(1.0, y1 / height)),
            ]
        if content.strip():
            texts.append(content)
        if "table" in label:
            contains_table = True
        if any(x in label for x in ("seal", "stamp", "signature")):
            contains_seal = True
        elements.append({
            "text": content,
            "label": label,
            "bbox_pixels": [float(v) for v in bbox] if len(bbox) == 4 else None,
            "bbox_norm": bbox_norm,
            "confidence": None,
            "block_id": block.get("block_id", idx),
            "block_order": block.get("block_order", idx),
        })
    markdown = root.get("markdown")
    if isinstance(markdown, dict):
        markdown_text = markdown.get("text", "")
    elif isinstance(markdown, str):
        markdown_text = markdown
    else:
        markdown_text = ""
    text = "\n".join(texts).strip() or markdown_text.strip()
    return {
        "text": text,
        "elements": elements,
        "contains_table": contains_table,
        "contains_stamp_or_signature": contains_seal,
        "needs_human_review": not bool(text) or any(
            marker in text.lower() for marker in ("unreadable", "illegible", "无法识别", "无法辨认")
        ),
        "raw_block_count": len(blocks),
        "markdown": markdown_text,
        "raw": raw,
    }


def is_batch_splittable_error(exc):
    """Return True only for failures that smaller batches can plausibly fix."""
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    if "outofmemory" in name or "out of memory" in message or "resourceexhausted" in name:
        return True
    markers = (
        "resource exhausted", "batch too large", "payload too large",
        "image too large", "too many pixels", "maximum image size",
        "batch dimension", "batch shape", "returned " ,
    )
    return any(marker in message for marker in markers)


def cache_init(db_path):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE IF NOT EXISTS vl_cache (cache_key TEXT PRIMARY KEY, response_json TEXT NOT NULL, created_at REAL NOT NULL)")
    con.commit()
    con.close()


def make_cache_key(job, pipeline_version, backend, server_url, api_model_name, use_seal, use_ocr_for_image_block, device="default", use_queues=True):
    try:
        package_version = importlib.metadata.version("paddleocr")
    except importlib.metadata.PackageNotFoundError:
        package_version = "unknown"
    raw = "|".join([
        str(job.get("cache_key", "")), pipeline_version, package_version, backend, server_url,
        str(api_model_name or "local-default"), str(bool(use_seal)), str(bool(use_ocr_for_image_block)),
        str(device), str(bool(use_queues)), "paddleocr-vl-precision-v3"
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def cache_get(db_path, key):
    con = sqlite3.connect(db_path, timeout=30)
    try:
        row = con.execute("SELECT response_json FROM vl_cache WHERE cache_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
    finally:
        con.close()


def cache_put(db_path, key, response):
    con = sqlite3.connect(db_path, timeout=30)
    try:
        con.execute("INSERT OR REPLACE INTO vl_cache(cache_key,response_json,created_at) VALUES(?,?,?)",
                    (key, json.dumps(response, ensure_ascii=False,
                                     default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x)), time.time()))
        con.commit()
    finally:
        con.close()


def load_jobs(path):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if not row.get("is_duplicate", False) and row.get("crop_path"):
                rows.append(row)
    return rows


def run_batch(jobs, output, batch_size, device, pipeline_version, use_seal,
              use_ocr_for_image_block, use_queues, backend, server_url,
              api_model_name, api_key, max_concurrency, cache_db, allow_remote=False, dry_run=False,
              max_batch_pixels=48_000_000):
    requested_device = device
    if backend == "local":
        device = resolve_paddle_device(device)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not jobs:
        output.write_text("", encoding="utf-8")
        return {"input_jobs": 0, "processed": 0, "model_loaded": False}
    if dry_run:
        with output.open("w", encoding="utf-8") as f:
            for job in jobs:
                f.write(json.dumps({"job_id": job["job_id"], "status": "DRY_RUN",
                                    "backend": "PaddleOCR-VL",
                                    "source": {"job_type": job.get("job_type", "region"),
                                               "page_no": job.get("page_no"),
                                               "source_bbox_pt": job.get("source_bbox_pt"),
                                               "crop_path": job.get("crop_path"),
                                               "source_region_job_ids": job.get("source_region_job_ids", [])}},
                                   ensure_ascii=False) + "\n")
        return {"input_jobs": len(jobs), "processed": len(jobs), "model_loaded": False, "dry_run": True}

    if backend != "local" and not allow_remote:
        raise ValueError("A VLM server backend requires explicit --allow-remote approval")

    cache_init(cache_db)
    started = time.time()
    processed = 0
    failed = 0
    latencies = []

    # Append mode makes interrupted runs resumable. Existing job IDs are skipped.
    completed = set()
    if output.exists():
        expected_keys = {j["job_id"]: make_cache_key(j, pipeline_version, backend, server_url, api_model_name,
                         use_seal, use_ocr_for_image_block, device, use_queues) for j in jobs}
        for line in output.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    prior = json.loads(line)
                    jid = prior.get("job_id")
                    if prior.get("status") in ("OK", "CACHED") and prior.get("cache_key") == expected_keys.get(jid):
                        completed.add(jid)
                except Exception:
                    continue
    pending = [j for j in jobs if j["job_id"] not in completed]
    cache_hits = 0
    cache_misses = []
    for job in pending:
        key = make_cache_key(job, pipeline_version, backend, server_url, api_model_name, use_seal, use_ocr_for_image_block, device, use_queues)
        cached = cache_get(cache_db, key)
        if cached is not None:
            with output.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"job_id": job["job_id"], "cache_key": key, "status": "CACHED",
                                    "backend": "PaddleOCR-VL", "pipeline_version": pipeline_version,
                                    "source": {"job_type": job.get("job_type", "region"),
                                               "page_no": job.get("page_no"),
                                               "source_bbox_pt": job.get("source_bbox_pt"),
                                               "crop_path": job.get("crop_path"),
                                               "source_region_job_ids": job.get("source_region_job_ids", [])},
                                    "result": cached}, ensure_ascii=False) + "\n")
            completed.add(job["job_id"])
            cache_hits += 1
        else:
            cache_misses.append(job)
    pending = cache_misses
    if not pending:
        return {"input_jobs": len(jobs), "pending_jobs": 0, "processed": 0, "failed": 0,
                "cache_hits": cache_hits, "model_loaded": False, "output": str(output)}

    try:
        from paddleocr import PaddleOCRVL
    except ImportError as exc:
        raise SystemExit(
            "PaddleOCR-VL is unavailable. Install PaddleOCR 3.7+ with the doc-parser extra "
            "and a platform-compatible PaddlePaddle wheel; see requirements-ocr.txt."
        ) from exc

    kwargs = {
        "pipeline_version": pipeline_version,
        "device": device,
        "use_queues": use_queues,
        "use_layout_detection": True,
        "use_seal_recognition": use_seal,
        "use_ocr_for_image_block": use_ocr_for_image_block,
    }
    if backend != "local":
        if not server_url:
            raise ValueError("--server-url is required when --backend is not local")
        kwargs["vl_rec_backend"] = backend
        kwargs["vl_rec_server_url"] = server_url
        if api_model_name:
            kwargs["vl_rec_api_model_name"] = api_model_name
        if api_key:
            kwargs["vl_rec_api_key"] = api_key
        kwargs["vl_rec_max_concurrency"] = max_concurrency
    model_init_started = time.time()
    pipeline = PaddleOCRVL(**kwargs)
    model_init_ms = round((time.time() - model_init_started) * 1000, 2)
    inference_started = time.time()

    from PIL import Image

    def infer_with_isolation(paths):
        try:
            outputs = list(pipeline.predict_iter(
                input=paths, use_queues=use_queues, use_layout_detection=True,
                use_seal_recognition=use_seal,
                use_ocr_for_image_block=use_ocr_for_image_block,
            ))
            if len(outputs) != len(paths):
                raise RuntimeError(f"PaddleOCR-VL returned {len(outputs)} outputs for {len(paths)} inputs")
            return outputs, [None] * len(paths), 0
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if not is_batch_splittable_error(exc):
                return [None] * len(paths), [error] * len(paths), 0
            if len(paths) == 1:
                try:
                    outputs = list(pipeline.predict_iter(
                        input=paths[0], use_queues=False, use_layout_detection=True,
                        use_seal_recognition=use_seal,
                        use_ocr_for_image_block=use_ocr_for_image_block,
                    ))
                    return ([outputs[0]] if outputs else [None]), ([None] if outputs else [error]), 0
                except Exception as one_exc:
                    return [None], [f"{type(one_exc).__name__}: {one_exc}"], 0
            mid = len(paths) // 2
            left, left_errs, left_splits = infer_with_isolation(paths[:mid])
            right, right_errs, right_splits = infer_with_isolation(paths[mid:])
            return left + right, left_errs + right_errs, left_splits + right_splits + 1

    pending_jobs = pending
    batches = build_batches(pending_jobs, max_items=batch_size, max_pixels=max_batch_pixels, size_buckets=True)
    isolation_splits = 0
    batch_pixel_counts = []
    with output.open("a", encoding="utf-8") as f:
        for batch_no, batch in enumerate(batches, 1):
            paths = [str(Path(j["crop_path"]).resolve()) for j in batch]
            batch_pixels = sum(int(j.get("pixel_count", 0)) for j in batch)
            batch_pixel_counts.append(batch_pixels)
            t0 = time.time()
            results, errors, splits = infer_with_isolation(paths)
            isolation_splits += splits
            batch_ms = round((time.time() - t0) * 1000, 2)
            for job, result, error in zip(batch, results, errors):
                source = {"job_type": job.get("job_type", "region"),
                          "page_no": job.get("page_no"),
                          "source_bbox_pt": job.get("source_bbox_pt"),
                          "crop_path": job.get("crop_path"),
                          "source_region_job_ids": job.get("source_region_job_ids", [])}
                if result is None:
                    record = {"job_id": job["job_id"], "status": "FAILED", "backend": "PaddleOCR-VL",
                              "error": error or "inference_failed", "batch_no": batch_no,
                              "batch_error_recovered_by_split": splits > 0, "source": source}
                    failed += 1
                else:
                    raw = result_json(result)
                    with Image.open(job["crop_path"]) as im:
                        width, height = im.size
                    normalized = normalize_vl_result(raw, width, height)
                    key = make_cache_key(job, pipeline_version, backend, server_url, api_model_name,
                                         use_seal, use_ocr_for_image_block, device, use_queues)
                    cache_put(cache_db, key, normalized)
                    record = {"job_id": job["job_id"], "cache_key": key, "status": "OK",
                              "backend": "PaddleOCR-VL", "pipeline_version": pipeline_version,
                              "batch_no": batch_no, "batch_size": len(batch),
                              "batch_pixels": batch_pixels, "batch_elapsed_ms": batch_ms,
                              "batch_isolation_splits": splits, "source": source, "result": normalized}
                f.write(json.dumps(record, ensure_ascii=False, default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x)) + "\n")
                f.flush()
                processed += 1
            latencies.append(batch_ms)

    inference_elapsed = time.time() - inference_started
    total_elapsed = time.time() - started
    return {
        "input_jobs": len(jobs), "pending_jobs": len(pending), "processed": processed,
        "failed": failed, "cache_hits": cache_hits, "batch_size": batch_size,
        "max_batch_pixels": max_batch_pixels, "batch_count": len(batches),
        "batch_pixel_counts": batch_pixel_counts, "batch_isolation_splits": isolation_splits,
        "device": device, "requested_device": requested_device,
        "backend": backend, "use_queues": use_queues,
        "model_init_ms": model_init_ms,
        "inference_elapsed_seconds": round(inference_elapsed, 2),
        "total_elapsed_seconds": round(total_elapsed, 2),
        "images_per_second": round(processed / max(inference_elapsed, 1e-6), 3),
        "batch_latency_ms_p50": percentile(latencies, 0.50),
        "batch_latency_ms_p95": percentile(latencies, 0.95),
        "cache_hit_ratio": round(cache_hits / max(len(jobs), 1), 4),
        "failed_ratio": round(failed / max(processed, 1), 4),
        "output": str(output),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("jobs_jsonl")
    ap.add_argument("--out", required=True)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--max-batch-pixels", type=int, default=48_000_000)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--pipeline-version", default="v1.6", choices=["v1", "v1.5", "v1.6"])
    ap.add_argument("--backend", default="local", choices=["local", "vllm-server", "sglang-server", "fastdeploy-server"])
    ap.add_argument("--server-url", default=os.getenv("PADDLEOCR_VL_SERVER_URL", ""))
    ap.add_argument("--api-model-name", default=os.getenv("PADDLEOCR_VL_API_MODEL", ""))
    ap.add_argument("--api-key", default=os.getenv("PADDLEOCR_VL_API_KEY", ""))
    ap.add_argument("--max-concurrency", type=int, default=4)
    ap.add_argument("--cache-db", default="work/cache/paddleocr-vl.sqlite")
    ap.add_argument("--allow-remote", action="store_true", help="Explicitly authorize sending routed crops to the configured VLM server")
    ap.add_argument("--no-queues", action="store_true")
    ap.add_argument("--disable-seal", action="store_true")
    ap.add_argument("--disable-ocr-image-block", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.batch_size < 1 or args.max_concurrency < 1 or args.max_batch_pixels < 1:
        ap.error("batch-size, max-concurrency and max-batch-pixels must be >= 1")
    jobs = load_jobs(args.jobs_jsonl)
    stats = run_batch(
        jobs, args.out, args.batch_size, args.device, args.pipeline_version,
        not args.disable_seal, not args.disable_ocr_image_block, not args.no_queues,
        args.backend, args.server_url, args.api_model_name, args.api_key,
        args.max_concurrency, args.cache_db, args.allow_remote, args.dry_run, args.max_batch_pixels,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
