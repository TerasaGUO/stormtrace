#!/usr/bin/env python3
"""Build a static copy of the dashboard for GitHub Pages.

The live dashboard is one HTML file that fetches four JSON endpoints. For a demo that anyone
can open without IRIS, this script captures those responses once and inlines them, replacing
`fetch` with a lookup table. The result is a single self-contained page in `demo/`.

    python3 tools/make_demo.py                       # against http://localhost:52773/stormtrace
    python3 tools/make_demo.py --base http://host/x  # against another running stack
"""
import argparse
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROUTES = ["/trace", "/dashboard", "/policy", "/transient/status"]
ASOF = "2026-12-11"

SHIM = """<script>
// Static demo: the four API calls the page makes are answered from data captured when this
// file was generated. Nothing here talks to IRIS. Regenerate with tools/make_demo.py.
const CAPTURED = __PAYLOAD__;
const capturedAt = "__CAPTURED_AT__";
window.fetch = function (url) {
  const u = new URL(url, location.href);
  const key = u.pathname.replace(/^.*\\/stormtrace/, "") + (u.search || "");
  const body = CAPTURED[key];
  if (body === undefined) return Promise.resolve(new Response("{}", {status: 404}));
  return Promise.resolve(new Response(JSON.stringify(body), {
    status: 200, headers: {"Content-Type": "application/json"},
  }));
};
document.addEventListener("DOMContentLoaded", () => {
  const note = document.createElement("div");
  note.style.cssText = "padding:8px 22px;border-bottom:1px solid #252d36;color:#93a1b0;font-size:12px";
  note.textContent = "Static snapshot — API responses captured " + capturedAt +
    ". Run ./run_all.sh locally for the live stack.";
  document.body.insertBefore(note, document.body.firstChild);
});
</script>
"""


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:52773/stormtrace")
    args = ap.parse_args()

    captured, stamp = {}, None
    for route in ROUTES:
        url = f"{route}?asOf={ASOF}" if route != "/transient/status" else route
        captured[url] = get(args.base, url)
        stamp = stamp or captured[url].get("asOf")
    print(f"captured {len(captured)} responses (asOf {stamp})", file=sys.stderr)

    html = (ROOT / "src/ui/index.html").read_text()
    shim = SHIM.replace("__PAYLOAD__", json.dumps(captured)).replace("__CAPTURED_AT__", stamp or "build time")
    html = html.replace("<script>\nconst $ =", shim + "<script>\nconst $ =", 1)

    # The receipt link points at a live endpoint; in the static copy it becomes a local file.
    receipt = get(args.base, f"/receipt?asOf={ASOF}")
    out = ROOT / "demo"
    out.mkdir(exist_ok=True)
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    html = html.replace('href="/stormtrace/receipt?asOf=2026-12-11"', 'href="receipt.json"')

    (out / "index.html").write_text(html)
    (out / ".nojekyll").write_text("")
    print(f"wrote {out/'index.html'} ({len(html)//1024} KB)")


if __name__ == "__main__":
    main()
