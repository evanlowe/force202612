#!/usr/bin/env python3
"""Fuse fast OCR and precision VLM evidence; keep critical discrepancies reviewable."""
import argparse
import difflib
import json
import re
from pathlib import Path


def map_bbox(bbox, src):
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or not src or len(src) != 4:
        return None
    x0, y0, x1, y1 = [float(x) for x in bbox]
    sx0, sy0, sx1, sy1 = [float(x) for x in src]
    return [round(sx0 + x0 * (sx1 - sx0), 2), round(sy0 + y0 * (sy1 - sy0), 2),
            round(sx0 + x1 * (sx1 - sx0), 2), round(sy0 + y1 * (sy1 - sy0), 2)]


def overlap_ratio(a, b):
    if not a or not b:
        return 0.0
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    iw = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    return inter / max(min(area_a, area_b), 1e-9)


def dedupe_tile_elements(elements, threshold=0.55):
    ordered = sorted(elements, key=lambda e: (e.get("bbox_pdf_pt") or [1e9, 1e9])[1])
    kept, removed = [], 0
    for item in ordered:
        text = re.sub(r"\s+", "", str(item.get("text", "")))
        box = item.get("bbox_pdf_pt")
        duplicate = None
        if text and box:
            for prior in kept:
                prior_text = re.sub(r"\s+", "", str(prior.get("text", "")))
                if text == prior_text and overlap_ratio(box, prior.get("bbox_pdf_pt")) >= threshold:
                    duplicate = prior
                    break
        if duplicate is None:
            kept.append(item)
        else:
            duplicate.setdefault("duplicate_tile_sources", []).append(item.get("job_id"))
            removed += 1
    return kept, removed


def read_jsonl(path):
    if not path:
        return {}
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            out[obj["job_id"]] = obj
    return out


def _norm_value(value):
    return re.sub(r"[\s,，。:：;；]+", "", str(value)).upper()


def critical_signatures(text):
    """Extract only candidate legal-critical literals; never decides correctness."""
    text = str(text or "")
    signatures = {}
    patterns = {
        "party": r"(?:甲方|乙方|委托方|受托方|买方|卖方|出租方|承租方)\s*[:：]?\s*([^\n；;。]{2,60})",
        "date": r"(?:19|20)\d{2}(?:年\s*\d{1,2}月\s*\d{1,2}日?|[-/.]\s*\d{1,2}[-/.]\s*\d{1,2})",
        "amount": r"(?:合同金额|总金额|价款|总价|金额|人民币|RMB|CNY|USD|EUR|JPY|美元)[^\n]{0,24}?([￥¥$]?\s*\d[\d,.]*(?:\.\d+)?\s*(?:亿元|万元|元|RMB|CNY|USD|EUR|JPY|美元)?)",
        "percentage": r"\d+(?:\.\d+)?\s*(?:%|％)",
        "account": r"(?:账号|账户|开户账号)\s*[:：]?\s*([0-9]{8,})",
        "clause_label": r"(?:第\s*[一二三四五六七八九十百千万零〇\d]+\s*[章节条]|\d+(?:\.\d+){0,4})",
    }
    for name, pattern in patterns.items():
        values = {_norm_value(m) for m in re.findall(pattern, text) if _norm_value(m)}
        if values:
            signatures[name] = values
    return signatures


def compare_critical_values(ocr_text, vision_text):
    """Directional comparison: every critical literal found by fast OCR must
    remain represented in the page-level precision transcript.
    """
    ocr = critical_signatures(ocr_text)
    vision = critical_signatures(vision_text)
    mismatches = {}
    for field, expected_values in ocr.items():
        observed_values = vision.get(field, set())
        missing = sorted(expected_values - observed_values)
        if missing:
            mismatches[field] = {"ocr_values": sorted(expected_values), "vision_values": sorted(observed_values),
                                 "missing_from_precision_transcript": missing}
    return mismatches


def main(manifest_path, results_path, out, ocr_results_path=None, routed_jobs_path=None):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    jobs = {j["job_id"]: j for j in manifest.get("jobs", [])}
    vision = read_jsonl(results_path)
    ocr = read_jsonl(ocr_results_path)
    routed = read_jsonl(routed_jobs_path)
    vision_by_page = {}
    for item in vision.values():
        source_meta = item.get("source", {}) if isinstance(item, dict) else {}
        if source_meta.get("job_type") == "page" and source_meta.get("page_no") is not None:
            vision_by_page[int(source_meta["page_no"])] = item

    by_page = {}
    stats = {"vision_used": 0, "page_level_vision_used": 0, "ocr_fallback": 0,
             "failed": 0, "cached": 0, "aliases_expanded": 0, "elements": 0,
             "critical_region_disagreements": 0, "critical_page_disagreements": 0}

    for job_id, job in jobs.items():
        vr, orr = vision.get(job_id), ocr.get(job_id)
        canonical = job.get("canonical_job_id")
        if canonical and canonical != job_id:
            if (not vr or vr.get("status") not in ("OK", "CACHED")) and canonical in vision:
                vr = vision[canonical]
                stats["aliases_expanded"] += 1
            if (not orr or orr.get("status") not in ("OK", "CACHED")) and canonical in ocr:
                orr = ocr[canonical]
                stats["aliases_expanded"] += 1

        vpayload = vr.get("result", {}) if vr and vr.get("status") in ("OK", "CACHED") else {}
        opayload = orr.get("result", {}) if orr and orr.get("status") in ("OK", "CACHED") else {}
        vtext = vpayload.get("text", "") if isinstance(vpayload, dict) else ""
        otext = opayload.get("text", "") if isinstance(opayload, dict) else ""
        chosen = vpayload if vtext else opayload
        if vtext:
            stats["vision_used"] += 1
        elif otext:
            stats["ocr_fallback"] += 1
        else:
            stats["failed"] += 1
        if vr and vr.get("status") == "CACHED":
            stats["cached"] += 1
        disagreement = bool(vtext and otext and _norm_value(vtext) != _norm_value(otext))
        critical_disagreement = bool(disagreement and compare_critical_values(otext, vtext))
        if critical_disagreement:
            stats["critical_region_disagreements"] += 1

        raw_elements = chosen.get("elements", []) if isinstance(chosen, dict) else []
        if not raw_elements and isinstance(opayload, dict):
            raw_elements = opayload.get("elements", [])
        mapped = []
        for element in raw_elements:
            if not isinstance(element, dict):
                continue
            item = dict(element)
            item["bbox_pdf_pt"] = map_bbox(element.get("bbox_norm"), job.get("source_bbox_pt"))
            item["job_id"] = job_id
            item["source_page"] = job.get("page_no")
            item["source_bbox_pt"] = job.get("source_bbox_pt")
            mapped.append(item)

        route_info = routed.get(job_id)
        route_required = bool((route_info and route_info.get("vision_route_reasons")) or job.get("vision_route_reasons"))
        page_vr = vision_by_page.get(int(job.get("page_no", 0)))
        page_vision_ok = bool(page_vr and page_vr.get("status") in ("OK", "CACHED"))
        vision_not_completed = route_required and not bool(vtext) and not page_vision_ok
        review = bool((chosen or {}).get("needs_human_review")) or critical_disagreement or not chosen or vision_not_completed
        record = {
            "job_id": job_id, "status": "REVIEW_REQUIRED" if review else "OK",
            "source_page": job.get("page_no"), "source_bbox_pt": job.get("source_bbox_pt"),
            "text": vtext or otext, "ocr_text": otext, "vision_text": vtext,
            "text_disagreement": disagreement, "critical_disagreement": critical_disagreement,
            "ocr_candidate_text": otext, "vision_candidate_text": vtext,
            "elements": mapped, "uncertain_spans": (chosen or {}).get("uncertain_spans", []),
            "needs_human_review": review, "vision_required_but_unavailable": vision_not_completed,
            "route_reasons": job.get("vision_route_reasons", []),
            "recognition_source": "vision" if vtext else ("ocr" if otext else "none"),
            "ocr_reused_from": orr.get("job_id") if orr and orr.get("job_id") != job_id else None,
        }
        by_page.setdefault(job.get("page_no", 0), []).append(record)
        stats["elements"] += len(mapped)

    output = {"schema_version": "1.1.0", "source_pdf": manifest.get("source_pdf"),
              "source_sha256": manifest.get("source_sha256"), "pages": [], "stats": stats}
    overlap_removed_total = 0
    for page_no in sorted(by_page):
        records = by_page[page_no]
        page_elements = [e for r in records for e in r.get("elements", [])]
        page_elements, overlap_removed = dedupe_tile_elements(page_elements)
        overlap_removed_total += overlap_removed
        page_elements.sort(key=lambda e: ((e.get("bbox_pdf_pt") or [0, 0, 0, 0])[1],
                                          (e.get("bbox_pdf_pt") or [0, 0, 0, 0])[0]))
        element_text = [e.get("text", "") for e in page_elements if e.get("text")]
        if element_text:
            page_ocr_text = "\n".join(element_text)
        else:
            unique_text, seen_text = [], set()
            for record in records:
                text = re.sub(r"\s+", "", record.get("ocr_text", ""))
                if text and text not in seen_text:
                    seen_text.add(text)
                    unique_text.append(record.get("ocr_text", ""))
            page_ocr_text = "\n".join(unique_text)

        page_vr = vision_by_page.get(int(page_no))
        page_payload = page_vr.get("result", {}) if page_vr and page_vr.get("status") in ("OK", "CACHED") else {}
        page_vlm_text = page_payload.get("text", "") if isinstance(page_payload, dict) else ""
        page_vlm_elements = []
        if page_vr and isinstance(page_payload, dict):
            page_bbox = (page_vr.get("source", {}) or {}).get("source_bbox_pt") or [0, 0, 0, 0]
            for element in page_payload.get("elements", []):
                if not isinstance(element, dict):
                    continue
                item = dict(element)
                item["bbox_pdf_pt"] = map_bbox(element.get("bbox_norm"), page_bbox)
                item["source_page"] = page_no
                item["recognition_source"] = page_vr.get("backend", "page_vlm")
                page_vlm_elements.append(item)

        critical_mismatches = compare_critical_values(page_ocr_text, page_vlm_text) if page_vlm_text else {}
        if critical_mismatches:
            stats["critical_page_disagreements"] += 1
        # Similarity is diagnostic only: page OCR from image regions may be partial.
        similarity = None
        if page_ocr_text and page_vlm_text:
            similarity = round(difflib.SequenceMatcher(None, _norm_value(page_ocr_text), _norm_value(page_vlm_text)).ratio(), 4)
        if page_vlm_text:
            final_page_text = page_vlm_text
            stats["page_level_vision_used"] += 1
        else:
            final_page_text = page_ocr_text
        if page_vr and page_vr.get("status") == "CACHED":
            stats["cached"] += 1
        page_vision_review = bool(page_vr and page_vr.get("status") not in ("OK", "CACHED"))
        page_review = (
            any(r.get("needs_human_review") for r in records)
            or page_vision_review
            or bool(page_payload.get("needs_human_review"))
            or bool(critical_mismatches)
        )
        output["pages"].append({
            "page_no": page_no,
            "regions": records,
            "elements": page_elements,
            "page_level_vision": {
                "status": page_vr.get("status"), "backend": page_vr.get("backend"),
                "pipeline_version": page_vr.get("pipeline_version"), "text": page_vlm_text,
                "elements": page_vlm_elements,
                "source_region_job_ids": (page_vr.get("source", {}) or {}).get("source_region_job_ids", []),
            } if page_vr else None,
            "ocr_region_text": page_ocr_text,
            "page_text_similarity_diagnostic": similarity,
            "critical_value_crosscheck": {"status": "MISMATCH" if critical_mismatches else ("COMPARED" if page_vlm_text else "NOT_RUN"),
                                          "mismatches": critical_mismatches},
            "overlap_duplicate_elements_removed": overlap_removed,
            "text": final_page_text,
            "needs_human_review": page_review,
        })
    output["stats"]["overlap_duplicate_elements_removed"] = overlap_removed_total
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": out, **stats}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job_manifest")
    ap.add_argument("vision_results_jsonl")
    ap.add_argument("--ocr-results")
    ap.add_argument("--routed-jobs")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    main(args.job_manifest, args.vision_results_jsonl, args.out, args.ocr_results, args.routed_jobs)
