#!/usr/bin/env python3
import json, subprocess, sys

QUERIES = [
    ("requests 24h", 'sum(count_over_time({job="caddy"}[24h]))'),
    ("unique IPs", 'count(count by (remote_ip) (count_over_time({job="caddy", remote_ip!=""}[24h])))'),
    ("hosts seen", 'count(count by (host) (count_over_time({job="caddy"}[24h])))'),
    ("error rate", 'sum(count_over_time({job="caddy", status=~"[45].."}[24h])) / sum(count_over_time({job="caddy"}[24h]))'),
    ("req/s by site", 'sum by (host) (rate({job="caddy"}[5m]))'),
    ("status codes", 'sum by (status) (count_over_time({job="caddy"}[24h]))'),
    ("topk IPs", 'topk(3, sum by (remote_ip) (count_over_time({job="caddy"}[24h])))'),
    ("topk URIs", 'topk(3, sum by (uri) (count_over_time({job="caddy"} | json uri="request.uri" [24h])))'),
    ("topk UAs", 'topk(3, sum by (ua) (count_over_time({job="caddy"} | regexp "User-Agent...\\x22(?P<ua>[^\\x22]*)" [24h])))'),
    ("uniq by host", 'count by (host) (count by (host, remote_ip) (count_over_time({job="caddy", remote_ip!=""}[24h])))'),
    ("bot share", 'sum(count_over_time({job="caddy"} |~ "(?i)(curl|wget|python|go-http|nikto|zgrab|masscan|nmap|sqlmap|nuclei|dirbuster|gobuster|ffuf|httpx|[0-9a-f]{32})" [24h])) / sum(count_over_time({job="caddy"}[24h]))'),
    ("top error URIs", 'topk(3, sum by (uri) (count_over_time({job="caddy", status=~"[45].."} | json uri="request.uri" [24h])))'),
]

def run(q):
    out = subprocess.run(
        ["curl", "-sG", "http://127.0.0.1:3100/loki/api/v1/query", "--data-urlencode", f"query={q}"],
        capture_output=True, text=True).stdout
    d = json.loads(out)
    if d["status"] != "success":
        return "ERR: " + str(d.get("message", ""))[:100]
    parts = []
    for x in d["data"]["result"][:4]:
        m = x["metric"]
        key = m.get("host") or m.get("remote_ip") or m.get("uri") or m.get("ua") or m.get("status") or "-"
        parts.append(f"{key}={x['value'][1]}")
    return " | ".join(parts) or "empty"

fails = 0
for name, q in QUERIES:
    r = run(q)
    if r.startswith("ERR"):
        fails += 1
    print(f"{name:18} {r}")
sys.exit(1 if fails else 0)