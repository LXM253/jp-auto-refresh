#!/usr/bin/env python3
"""Build jp.yaml (Mihomo proxies only) from the VPN Gate public server list.

Filters Japanese TCP OpenVPN volunteer nodes, classifies exit IPs with
ip-api (proxy/hosting flags) and tiers them by name prefix so the client
config can group them with regex filters:
  JP-A..  clean residential (proxy=false, hosting=false)
  JP-B..  residential but proxy-flagged
  JP-P..  public-vpn relays (University of Tsukuba), last resort only

No credentials of any user are involved: VPN Gate nodes use the public
vpn/vpn login and the list itself is public data.
"""
import base64
import csv
import io
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone

CSV_URL = os.environ.get("VPNGATE_CSV_URL", "https://www.vpngate.net/api/iphone/")
OUT = os.environ.get("OUT_PATH", "jp.yaml")
CAPS = {"A": 16, "B": 16, "P": 6}


def fetch_csv() -> str:
    if os.path.exists(CSV_URL):  # local file, for testing
        return open(CSV_URL, encoding="utf-8", errors="replace").read()
    req = urllib.request.Request(CSV_URL, headers={"User-Agent": "jp-auto-refresh/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def parse_ovpn(text: str):
    """Return dict of Mihomo openvpn fields, or None if not a usable TCP node."""
    if re.search(r"^tls-auth\b", text, re.M) or "<tls-auth>" in text:
        return None  # keep to the plain ca/cert/key shape Mihomo handles well
    proto = re.search(r"^proto\s+(\S+)", text, re.M)
    if not proto or not proto.group(1).startswith("tcp"):
        return None  # front proxies usually do not forward UDP
    remote = re.search(r"^remote\s+(\S+)\s+(\d+)", text, re.M)
    if not remote:
        return None
    def opt(name, default=None):
        m = re.search(rf"^{name}\s+(\S+)", text, re.M)
        return m.group(1) if m else default
    def block(tag):
        m = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.S)
        return m.group(1).strip() if m else None
    ca, cert, key = block("ca"), block("cert"), block("key")
    if not (ca and cert and key):
        return None
    cipher = opt("cipher", "AES-128-CBC")
    return {
        "server": remote.group(1),
        "port": int(remote.group(2)),
        "cipher": cipher,
        "auth": opt("auth", "SHA1"),
        "comp-lzo": opt("comp-lzo", "no"),
        "ca": ca, "cert": cert, "key": key,
    }


def classify(ips):
    """ip-api batch lookup -> {ip: (proxy, hosting)}. Empty dict on failure."""
    out = {}
    for i in range(0, len(ips), 100):
        chunk = ips[i:i + 100]
        body = json.dumps([{"query": ip, "fields": "query,proxy,hosting"} for ip in chunk]).encode()
        req = urllib.request.Request(
            "http://ip-api.com/batch", data=body,
            headers={"Content-Type": "application/json", "User-Agent": "jp-auto-refresh/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                for row in json.loads(r.read()):
                    out[row["query"]] = (bool(row.get("proxy")), bool(row.get("hosting")))
        except Exception as e:  # classification is best-effort; tier B is the safe default
            print(f"ip-api batch failed: {e}", file=sys.stderr)
    return out


def main():
    rows = []
    reader = csv.reader(io.StringIO(fetch_csv()))
    header = None
    for row in reader:
        if not row or row[0].startswith("*"):
            continue
        if row[0].startswith("#"):
            header = [c.lstrip("#") for c in row]
            continue
        if header and len(row) == len(header):
            rows.append(dict(zip(header, row)))

    candidates = []
    for r in rows:
        if r.get("CountryShort") != "JP":
            continue
        try:
            conf = base64.b64decode(r["OpenVPN_ConfigData_Base64"]).decode("utf-8", "replace")
        except Exception:
            continue
        node = parse_ovpn(conf)
        if node:
            node["hostname"] = r["HostName"]
            node["ip"] = r["IP"]
            node["score"] = int(r.get("Score") or 0)
            candidates.append(node)
    candidates.sort(key=lambda n: -n["score"])
    print(f"JP TCP candidates: {len(candidates)}", file=sys.stderr)

    flags = classify(sorted({n["ip"] for n in candidates}))
    tiers = {"A": [], "B": [], "P": []}
    for n in candidates:
        if n["hostname"].startswith("public-vpn"):
            tier = "P"
        else:
            proxy, hosting = flags.get(n["ip"], (True, False))
            if hosting:
                continue  # datacenter exit, not home broadband
            tier = "B" if proxy else "A"
        if len(tiers[tier]) < CAPS[tier]:
            tiers[tier].append(n)

    if not tiers["A"] and not tiers["B"]:
        print("No usable JP residential nodes; refusing to overwrite", file=sys.stderr)
        sys.exit(1)

    lines = [
        "# Japan home-broadband pool (VPN Gate volunteers), auto-generated.",
        f"# Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"# Tiers: A clean residential={len(tiers['A'])}  B proxy-flagged={len(tiers['B'])}  P public relay={len(tiers['P'])}",
        "# Traffic exits via strangers' volunteer nodes: no important accounts/passwords/payments.",
        "proxies:",
    ]
    for tier in "ABP":
        for i, n in enumerate(tiers[tier], 1):
            name = f"JP-{tier}{i:02d}-{n['hostname']}"
            lines += [
                f"  - name: {json.dumps(name)}",
                "    type: openvpn",
                f"    server: {json.dumps(n['server'])}",
                f"    port: {n['port']}",
                "    proto: tcp",
                "    udp: false",
                '    username: "vpn"',
                '    password: "vpn"',
                f"    cipher: {n['cipher']}",
                f"    data-ciphers: [{n['cipher']}]",
                f"    data-ciphers-fallback: {n['cipher']}",
                f"    auth: {n['auth']}",
                f"    comp-lzo: {json.dumps(n['comp-lzo'])}",
            ]
            for field in ("ca", "cert", "key"):
                lines.append(f"    {field}: |")
                lines += [f"      {ln}" for ln in n[field].splitlines()]
    open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"Wrote {OUT}: A={len(tiers['A'])} B={len(tiers['B'])} P={len(tiers['P'])}", file=sys.stderr)


if __name__ == "__main__":
    main()
