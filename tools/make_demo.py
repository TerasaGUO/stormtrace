#!/usr/bin/env python3
"""Build static copies of the two pages for GitHub Pages.

The live app is two HTML files that fetch JSON from the same REST app. For a demo anyone can
open without IRIS, this script captures those responses once and inlines them, replacing `fetch`
with a lookup table. Output: `demo/index.html` (dashboard) and `demo/receipt-view.html` (the
receipt reader) plus `demo/receipt.json` for the download button.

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
// Static demo: every API call the page makes is answered from data captured when this file was
// generated. Nothing here talks to IRIS. Regenerate with tools/make_demo.py.
const CAPTURED = __PAYLOAD__;
const capturedAt = "__CAPTURED_AT__";
window.fetch = function (url) {
  const u = new URL(url, location.href);
  const key = /\\/receipt$/.test(u.pathname)
    ? "/receipt"
    : u.pathname.replace(/^.*\\/stormtrace/, "") + (u.search || "");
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


def inline(html, captured, stamp):
    shim = SHIM.replace("__PAYLOAD__", json.dumps(captured)).replace("__CAPTURED_AT__", stamp)
    return html.replace("<script>\n", shim + "<script>\n", 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:52773/stormtrace")
    args = ap.parse_args()

    captured, stamp = {}, None
    for route in ROUTES:
        url = f"{route}?asOf={ASOF}" if route != "/transient/status" else route
        captured[url] = get(args.base, url)
        stamp = stamp or captured[url].get("asOf")
    receipt = get(args.base, f"/receipt?asOf={ASOF}")
    captured["/receipt"] = receipt
    print(f"captured {len(captured)} responses (asOf {stamp})", file=sys.stderr)

    out = ROOT / "demo"
    out.mkdir(exist_ok=True)
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")

    dash = inline((ROOT / "src/ui/index.html").read_text(), captured, stamp or "build time")
    dash = dash.replace('href="/stormtrace/receipt?asOf=2026-12-11"', 'href="receipt.json"')
    dash = dash.replace('href="/stormtrace/receipt/view?asOf=2026-12-11"', 'href="receipt-view.html"')
    (out / "index.html").write_text(dash)

    rv = inline((ROOT / "src/ui/receipt.html").read_text(), captured, stamp or "build time")
    rv = rv.replace('href="/stormtrace/receipt?asOf=2026-12-11"', 'href="receipt.json"')
    # the page re-points the download button at runtime; keep it on the bundled file here
    rv = rv.replace('$("download").href = "/stormtrace/receipt?asOf=" + asOf;',
                    '$("download").href = "receipt.json";')
    rv = rv.replace('href="/stormtrace/"', 'href="index.html"')
    (out / "receipt-view.html").write_text(rv)

    (out / ".nojekyll").write_text("")
    print(f"wrote {out/'index.html'} and {out/'receipt-view.html'}")


if __name__ == "__main__":
    main()
