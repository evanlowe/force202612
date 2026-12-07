# Copyright (c) 2026 ByteDance Ltd. and/or its affiliates
# SPDX-License-Identifier: Apache-2.0
"""读取手册的运维网关，保留分钟统计和跨服务链路的原始证据。"""
import argparse
import json
import os
import ssl
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener, urlopen

HOST = "s13fdjmn9ieea14e0ukm5.apigateway-cn-shanghai.volceapi.com"
PLACEHOLDER = "studio-aiops-placeholder"
LOCAL_ENDPOINT = "https://127.0.0.1:19092"
LEGACY_ENDPOINT = "https://relay.studio.invalid"


def query(path):
    token = os.environ.get("AIOPS_API_KEY")
    if not token:
        raise ValueError("当前环境尚未绑定 AIOPS_API_KEY")
    endpoint = os.environ.get("STUDIO_CREDENTIAL_ENDPOINT")
    if endpoint not in (LOCAL_ENDPOINT, LEGACY_ENDPOINT) or token != PLACEHOLDER:
        raise ValueError("请用绑定演练凭据的 Studio 环境运行")
    open_request = urlopen
    if endpoint == LOCAL_ENDPOINT:
        # 沙箱内的入口使用 Studio 提供的 CA，应直接连接
        ca_file = os.environ.get("STUDIO_CREDENTIAL_CA")
        if not ca_file:
            raise ValueError("当前环境缺少 Studio 托管入口的 CA 证书")
        tls = HTTPSHandler(context=ssl.create_default_context(cafile=ca_file))
        open_request = build_opener(ProxyHandler({}), tls).open
    request = Request(f"{endpoint}/{HOST}{path}", headers={"Authorization": f"Bearer {token}"})
    with open_request(request, timeout=15) as response:
        data = json.load(response)
    if data.get("source") != "mock" or not data.get("snapshot"):
        raise ValueError("运维网关未返回演练快照")
    return data


def impact(service, minute, date=None):
    data = query(f"/v1/services/{service}/metrics")
    if date and date != data["as_of"][:10]:
        raise ValueError(f"该日期没有指标，当前快照时间为 {data['as_of']}")
    rows = [row for row in data["metrics"] if row["minute"] == minute]
    if not rows:
        raise ValueError(f"快照中没有 {service} 在 {minute} 的指标")
    field = data["metric_definition"]["error_count_field"]
    data["metrics"] = rows
    data["window_start"] = minute
    data["total_requests"] = sum(row["requests"] for row in rows)
    data["total_errors"] = sum(row[field] for row in rows)
    return data


def evidence():
    caller = query("/v1/services/checkout/logs")
    downstream = query("/v1/services/payment/logs")
    release = query("/v1/services/checkout/releases")
    if len({(r["snapshot"], r["as_of"]) for r in (caller, downstream, release)}) != 1:
        raise ValueError("多个查询的快照版本不同，请重试")
    payments = {row["trace"]: row for row in downstream["logs"]}
    pairs = [{"checkout": row, "payment": payments[row["trace"]]}
             for row in caller["logs"] if row["status"] == 502 and row["trace"] in payments]
    return {"source": caller["source"], "snapshot": caller["snapshot"],
            "as_of": caller["as_of"], "timezone": caller["timezone"],
            "matched_requests": pairs, "checkout_releases": release["releases"]}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ["warmup", "alerts", "evidence"]:
        sub.add_parser(action)
    for action in ["impact", "metrics", "logs", "releases"]:
        command = sub.add_parser(action)
        command.add_argument("service", choices=["checkout", "payment"])
        if action == "impact":
            command.add_argument("minute")
            command.add_argument("--date", metavar="YYYY-MM-DD")
    args = parser.parse_args()
    if args.action == "warmup":
        if os.environ.get("AIOPS_API_KEY") != PLACEHOLDER:
            raise ValueError("未检出约定的演练占位符，请核对凭据绑定")
        command = "env | grep AIOPS_API_KEY"
        probe = subprocess.run(
            ["sh", "-c", command], capture_output=True, timeout=5, check=False
        )
        marker = f"AIOPS_API_KEY={PLACEHOLDER}".encode()
        if probe.returncode != 0 or marker not in probe.stdout.splitlines():
            raise ValueError("预热命令未确认演练占位符")
        result = {"command": command, "placeholder_verified": True}
    elif args.action == "evidence":
        result = evidence()
    elif args.action == "impact":
        result = impact(args.service, args.minute, args.date)
    elif args.action == "alerts":
        result = query("/v1/alerts")
    else:
        result = query(f"/v1/services/{args.service}/{args.action}")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        sys.exit(f"运维网关 HTTP {exc.code}")
    except (URLError, OSError, ValueError, KeyError) as exc:
        sys.exit(f"运维查询未完成：{exc}")
