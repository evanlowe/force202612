#!/usr/bin/env python3
"""Plan page-first / region-second OCR jobs for image-heavy contract PDFs.

Full-page scans and image-dense hybrid pages become one page-level OCR job. Sparse
hybrid pages become image-region jobs. All jobs preserve source page coordinates.
"""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path

import fitz
from PIL import Image, ImageOps

try:
    from .common import dump_json, sha256_file
except ImportError:
    from common import dump_json, sha256_file


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dhash(image: Image.Image, hash_size: int = 8) -> str:
    img = ImageOps.grayscale(image).resize((hash_size + 1, hash_size))
    # Grayscale images are one byte per pixel; avoid the deprecated getdata() API.
    px = img.tobytes()
    bits = []
    for y in range(hash_size):
        row = px[y * (hash_size + 1):(y + 1) * (hash_size + 1)]
        bits.extend(row[x] > row[x + 1] for x in range(hash_size))
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return f"{value:016x}"


def hamming_hex(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def _rect_union_area(rects, page_rect=None):
    """Exact axis-aligned rectangle union area using an x-sweep."""
    clipped = []
    for rect in rects:
        r = fitz.Rect(rect)
        if page_rect is not None:
            r = r & page_rect
        if not r.is_empty and r.width > 0 and r.height > 0:
            clipped.append((r.x0, r.y0, r.x1, r.y1))
    xs = sorted({x for r in clipped for x in (r[0], r[2])})
    area = 0.0
    for left, right in zip(xs, xs[1:]):
        if right <= left:
            continue
        intervals = sorted((y0, y1) for x0, y0, x1, y1 in clipped if x0 < right and x1 > left)
        if not intervals:
            continue
        y_start, y_end = intervals[0]
        y_total = 0.0
        for y0, y1 in intervals[1:]:
            if y0 <= y_end:
                y_end = max(y_end, y1)
            else:
                y_total += y_end - y_start
                y_start, y_end = y0, y1
        y_total += y_end - y_start
        area += (right - left) * y_total
    return area


def _text_chars(page):
    return len("".join(page.get_text("text").split()))


def _page_image_rects(page):
    """Return all displayed image instances, including inline images when supported."""
    rects = []
    try:
        # get_image_info sees displayed instances without loading full image bytes.
        for info in page.get_image_info(hashes=False, xrefs=False):
            bbox = info.get("bbox")
            if not bbox:
                continue
            rect = fitz.Rect(bbox)
            if rect.is_valid and not rect.is_empty and rect.width > 1 and rect.height > 1:
                rects.append((info.get("xref"), rect))
        if rects:
            return rects
    except Exception:
        pass
    # Compatibility fallback for older PyMuPDF versions.
    seen = set()
    for image in page.get_images(full=True):
        xref = image[0]
        try:
            for rect in page.get_image_rects(xref):
                key = tuple(round(v, 2) for v in (rect.x0, rect.y0, rect.x1, rect.y1))
                if key not in seen and rect.is_valid and rect.width > 1 and rect.height > 1:
                    seen.add(key)
                    rects.append((xref, rect))
        except Exception:
            continue
    return rects


def _tile_image(image: Image.Image, max_side: int, overlap: int):
    w, h = image.size
    if max(w, h) <= max_side:
        return [(image, 0, 0)]
    step = max(1, max_side - overlap)
    xs = list(range(0, max(w - max_side, 0) + 1, step))
    ys = list(range(0, max(h - max_side, 0) + 1, step))
    if not xs or xs[-1] != max(0, w - max_side):
        xs.append(max(0, w - max_side))
    if not ys or ys[-1] != max(0, h - max_side):
        ys.append(max(0, h - max_side))
    return [(image.crop((x, y, min(w, x + max_side), min(h, y + max_side))), x, y)
            for y in sorted(set(ys)) for x in sorted(set(xs))]


def _clip_rect(rect, page_rect, pad_pt):
    r = fitz.Rect(rect)
    r.x0 -= pad_pt
    r.y0 -= pad_pt
    r.x1 += pad_pt
    r.y1 += pad_pt
    r.intersect(page_rect)
    return r


def _adaptive_dpi(page_rect, requested_dpi, max_page_side, max_page_pixels):
    max_dim_pt = max(page_rect.width, page_rect.height)
    dpi_by_side = 72.0 * max_page_side / max(max_dim_pt, 1.0)
    dpi_by_pixels = 72.0 * math.sqrt(max_page_pixels / max(page_rect.width * page_rect.height, 1.0))
    return max(1.0, min(float(requested_dpi), dpi_by_side, dpi_by_pixels))


def plan(pdf_path, out_dir, dpi=300, max_side=1800, overlap=144,
         min_area_ratio=0.002, padding_ratio=0.015, near_dup_hamming=0,
         dense_image_count=4, dense_coverage=0.20, max_page_side=3600,
         max_page_pixels=16_000_000):
    source = Path(pdf_path)
    out = Path(out_dir)
    crops_dir = out / "image-jobs"
    crops_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(source))
    jobs, page_summaries = [], []
    exact_seen, phash_seen = {}, []
    duplicate_count = region_count = 0
    source_hash = sha256_file(source)

    for page_index, page in enumerate(doc):
        page_no = page_index + 1
        page_rect = page.rect
        page_area = max(page_rect.width * page_rect.height, 1.0)
        chars = _text_chars(page)
        image_rects = _page_image_rects(page)
        rects_only = [r for _, r in image_rects]
        coverage = min(1.0, _rect_union_area(rects_only, page_rect) / page_area)
        image_count = len(image_rects)
        full_scan = chars < 40 and coverage >= 0.60
        dense_hybrid = (
            coverage >= 0.40
            or (image_count >= dense_image_count and coverage >= dense_coverage)
            or image_count >= dense_image_count * 3
        )
        page_mode = "full_page_scan" if full_scan else ("full_page_hybrid" if dense_hybrid else "sparse_regions")

        if page_mode != "sparse_regions":
            candidates = [{
                "rect": fitz.Rect(page_rect),
                "role_hint": page_mode,
                "priority": 100 if full_scan else 90,
                "reason": "low_text_high_image_coverage" if full_scan else "image_dense_page_context",
                "is_page_job": True,
            }]
            effective_dpi = _adaptive_dpi(page_rect, dpi, max_page_side, max_page_pixels)
        else:
            candidates = []
            for _, rect in image_rects:
                ratio = rect.width * rect.height / page_area
                if ratio < min_area_ratio:
                    continue
                role = "embedded_image" if ratio >= 0.03 else "small_graphic_or_stamp"
                candidates.append({
                    "rect": rect, "role_hint": role,
                    "priority": 85 if role == "embedded_image" else 45,
                    "reason": "embedded_image_region", "is_page_job": False,
                })
            effective_dpi = float(dpi)

        emitted = 0
        for region_idx, candidate in enumerate(candidates, start=1):
            rect = _clip_rect(candidate["rect"], page_rect,
                              max(page_rect.width, page_rect.height) * padding_ratio if not candidate["is_page_job"] else 0)
            if rect.is_empty or rect.width < 2 or rect.height < 2:
                continue
            scale = effective_dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=rect,
                                  colorspace=fitz.csRGB, alpha=False)
            region_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

            # Avoid tiling a page-level job: keep its global reading-order context.
            tiles = [(region_img, 0, 0)] if candidate["is_page_job"] else _tile_image(region_img, max_side, overlap)
            region_count += 1
            for tile_idx, (tile, tx, ty) in enumerate(tiles, start=1):
                buf = io.BytesIO()
                tile.save(buf, format="PNG", optimize=True)
                data = buf.getvalue()
                digest = sha256_bytes(data)
                perceptual = dhash(tile)
                duplicate_of = exact_seen.get(digest)
                if duplicate_of is None and near_dup_hamming > 0:
                    for old_hash, old_job in phash_seen:
                        if hamming_hex(perceptual, old_hash) <= near_dup_hamming:
                            duplicate_of = old_job
                            break
                job_id = f"p{page_no:04d}-r{region_idx:03d}-t{tile_idx:03d}"
                crop_name = f"{job_id}-{digest[:10]}.png"
                crop_path = crops_dir / crop_name
                if duplicate_of is None:
                    crop_path.write_bytes(data)
                    exact_seen[digest] = job_id
                    phash_seen.append((perceptual, job_id))
                    crop_path_value = str(crop_path)
                else:
                    duplicate_count += 1
                    crop_path_value = None

                px_per_pt_x = region_img.width / max(rect.width, 1e-6)
                px_per_pt_y = region_img.height / max(rect.height, 1e-6)
                source_bbox = [
                    round(rect.x0 + tx / px_per_pt_x, 2),
                    round(rect.y0 + ty / px_per_pt_y, 2),
                    round(rect.x0 + min(tx + tile.width, region_img.width) / px_per_pt_x, 2),
                    round(rect.y0 + min(ty + tile.height, region_img.height) / px_per_pt_y, 2),
                ]
                jobs.append({
                    "job_id": job_id, "cache_key": digest, "source_sha256": source_hash,
                    "page_no": page_no, "region_index": region_idx, "tile_index": tile_idx,
                    "source_bbox_pt": source_bbox, "crop_path": crop_path_value,
                    "canonical_job_id": duplicate_of or job_id, "is_duplicate": duplicate_of is not None,
                    "pixel_width": tile.width, "pixel_height": tile.height,
                    "pixel_count": tile.width * tile.height,
                    "effective_dpi": round(effective_dpi, 1),
                    "role_hint": candidate["role_hint"],
                    "task_type": "page_ocr" if candidate["is_page_job"] else "region_ocr",
                    "page_processing_mode": page_mode,
                    "priority": candidate["priority"], "planner_reason": candidate["reason"],
                    "text_layer_chars_on_page": chars,
                    "page_image_coverage": round(coverage, 4),
                    "page_image_count": image_count,
                    "perceptual_hash": perceptual,
                })
                emitted += 1

        page_summaries.append({
            "page_no": page_no, "page_width_pt": round(page_rect.width, 3),
            "page_height_pt": round(page_rect.height, 3), "rotation": page.rotation,
            "native_text_chars": chars, "embedded_image_count": image_count,
            "image_coverage_estimate": round(coverage, 4),
            "full_page_scan": full_scan, "page_processing_mode": page_mode,
            "effective_recognition_dpi": round(effective_dpi, 1),
            "candidate_regions": len(candidates), "recognition_jobs_including_aliases": emitted,
        })

    unique_jobs = [j for j in jobs if not j["is_duplicate"]]
    manifest = {
        "schema_version": "1.1.0", "source_pdf": str(source.resolve()), "source_sha256": source_hash,
        "planner": {
            "dpi": dpi, "max_tile_side": max_side, "overlap_px": overlap,
            "min_area_ratio": min_area_ratio, "padding_ratio": padding_ratio,
            "dense_image_count": dense_image_count, "dense_coverage": dense_coverage,
            "max_page_side": max_page_side, "max_page_pixels": max_page_pixels,
            "near_duplicate_hamming": near_dup_hamming,
            "image_inventory_method": "PyMuPDF Page.get_image_info with compatibility fallback",
        },
        "stats": {
            "page_count": len(doc), "regions": region_count, "jobs_total": len(jobs),
            "jobs_unique": len(unique_jobs), "duplicate_jobs": duplicate_count,
            "dedup_ratio": round(duplicate_count / max(len(jobs), 1), 4),
            "pages_full_page": sum(1 for p in page_summaries if p["page_processing_mode"] != "sparse_regions"),
            "pages_sparse_regions": sum(1 for p in page_summaries if p["page_processing_mode"] == "sparse_regions"),
        },
        "pages": page_summaries, "jobs": jobs,
    }
    dump_json(manifest, out / "image-job-manifest.json")
    # Keep aliases in the orchestration manifest/JSONL so downstream routing can
    # fan canonical OCR evidence back to every source page occurrence. The OCR
    # worker itself filters aliases and only infers canonical image bytes once.
    with (out / "image-jobs.jsonl").open("w", encoding="utf-8") as f:
        for job in jobs:
            f.write(json.dumps(job, ensure_ascii=False) + "\n")
    print(json.dumps({"manifest": str(out / "image-job-manifest.json"), **manifest["stats"]}, ensure_ascii=False, indent=2))
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--max-side", type=int, default=1800)
    ap.add_argument("--overlap", type=int, default=144)
    ap.add_argument("--min-area-ratio", type=float, default=0.002)
    ap.add_argument("--padding-ratio", type=float, default=0.015)
    ap.add_argument("--near-dup-hamming", type=int, default=0)
    ap.add_argument("--dense-image-count", type=int, default=4)
    ap.add_argument("--dense-coverage", type=float, default=0.20)
    ap.add_argument("--max-page-side", type=int, default=3600)
    ap.add_argument("--max-page-pixels", type=int, default=16_000_000)
    a = ap.parse_args()
    plan(a.pdf, a.out_dir, a.dpi, a.max_side, a.overlap, a.min_area_ratio,
         a.padding_ratio, a.near_dup_hamming, a.dense_image_count, a.dense_coverage,
         a.max_page_side, a.max_page_pixels)
