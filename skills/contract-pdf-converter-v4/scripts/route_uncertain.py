#!/usr/bin/env python3
"""Route only uncertain or legally high-risk OCR jobs to page-level precision."""
import argparse
import json
import re
from pathlib import Path

CRITICAL = re.compile(
    r"(?:合同金额|总金额|金额|价款|总价|人民币|RMB|CNY|USD|EUR|JPY|美元)\s*[:：]?\s*[￥¥$]?\s*[0-9][0-9,.]*"
    r"|[0-9]+(?:\.[0-9]+)?\s*[％%]"
    r"|(?:19|20)[0-9]{2}(?:年[0-9]{1,2}月[0-9]{1,2}日?|[-/.][0-9]{1,2}[-/.][0-9]{1,2})"
    r"|(?:甲方|乙方|委托方|受托方|买方|卖方)\s*[:：]"
    r"|(?:账号|账户|开户账号)\s*[:：]?\s*[0-9]{8,}", re.I
)


def read_jsonl(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            out[item.get("job_id")] = item
    return out


def main(jobs_path, ocr_path, out, threshold):
    jobs = [json.loads(x) for x in Path(jobs_path).read_text(encoding="utf-8").splitlines() if x.strip()]
    results = read_jsonl(ocr_path)
    routed, skipped = [], []
    alias_reused = 0
    for job in jobs:
        result = results.get(job["job_id"])
        canonical = job.get("canonical_job_id")
        if result is None and canonical and canonical != job["job_id"]:
            result = results.get(canonical)
            if result is not None:
                alias_reused += 1
        payload = (result or {}).get("result", {})
        if not isinstance(payload, dict):
            payload = {}
        elements = payload.get("elements", [])
        uncertain = payload.get("uncertain_spans", [])
        text = str(payload.get("text", ""))
        confidence_meta = payload.get("confidence", {}) or {}
        confidences = [
            float(e["confidence"]) for e in elements
            if isinstance(e, dict) and e.get("confidence") is not None
        ]
        if confidence_meta.get("min") is not None:
            confidences.append(float(confidence_meta["min"]))
        min_conf = min(confidences) if confidences else None
        critical = bool(CRITICAL.search(text)) or any(
            CRITICAL.search(str(e.get("text", ""))) for e in elements if isinstance(e, dict)
        )
        has_table = bool(payload.get("contains_table") or payload.get("tables"))
        has_stamp = bool(payload.get("contains_stamp_or_signature") or payload.get("seal_texts"))
        reasons = []
        if result is None:
            reasons.append("ocr_result_missing")
        elif result.get("status") == "FAILED":
            reasons.append("ocr_failed")
        if not text.strip():
            reasons.append("empty_ocr_text")
        if min_conf is None:
            # No confidence scores means the fast path cannot establish reliability.
            reasons.append("ocr_confidence_unavailable")
        elif min_conf < threshold:
            reasons.append("low_ocr_confidence")
        if uncertain:
            reasons.append("uncertain_spans")
        if critical:
            reasons.append("critical_contract_content")
        if has_table:
            reasons.append("table_region")
        if has_stamp:
            reasons.append("stamp_or_signature")
        if payload.get("needs_human_review"):
            reasons.append("ocr_requested_review")

        enriched = dict(job)
        enriched["vision_route_reasons"] = sorted(set(reasons))
        enriched["ocr_min_confidence"] = min_conf
        enriched["ocr_uncertain_span_count"] = len(uncertain)
        enriched["ocr_text_preview"] = text[:500]
        enriched["ocr_result_reused_from"] = canonical if result is not None and result.get("job_id") != job["job_id"] else None
        if reasons:
            routed.append(enriched)
        else:
            skipped.append(job["job_id"])

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with Path(out).open("w", encoding="utf-8") as f:
        for item in routed:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    print(json.dumps({
        "input_jobs": len(jobs), "vision_jobs": len(routed), "ocr_only_jobs": len(skipped),
        "missing_ocr_results": sum("ocr_result_missing" in j["vision_route_reasons"] for j in routed),
        "dedup_alias_results_reused": alias_reused,
        "threshold": threshold, "output": out,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("jobs_jsonl")
    ap.add_argument("ocr_results_jsonl")
    ap.add_argument("--out", required=True)
    ap.add_argument("--confidence-threshold", type=float, default=0.90)
    a = ap.parse_args()
    main(a.jobs_jsonl, a.ocr_results_jsonl, a.out, a.confidence_threshold)
