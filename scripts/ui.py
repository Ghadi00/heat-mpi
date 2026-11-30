#!/usr/bin/env python3
"""ui.py -- a small web page for running build/heat with chosen parameters.

Usage (on a VM, from the repository folder, after `make`):
    python3 scripts/ui.py            # then open http://localhost:8080
    python3 scripts/ui.py --port 9000

From your laptop, forward the port first:  ssh -L 8080:localhost:8080 <vm>
Only the Python standard library is needed; the heat map needs numpy and
matplotlib (scripts/plot_field.py) and is skipped if they are missing.
The server listens on 127.0.0.1 only.
"""
import argparse
import base64
import html
import os
import shutil
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAT = os.path.join(ROOT, "build", "heat")
PLOT = os.path.join(ROOT, "scripts", "plot_field.py")
HOSTS = os.path.join(ROOT, "hosts")

DEFAULTS = {"case": "2", "N": "256", "r": "0.2", "mode": "steps", "T": "0.05",
            "steps": "500", "decomp": "serial", "halo": "shift", "np": "4",
            "where": "local", "map": "node", "plot": "on", "unstable": ""}

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>heat-mpi runner</title>
<style>
 body{{font-family:system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#222}}
 h1{{font-size:1.4em}} form{{display:grid;grid-template-columns:180px 1fr;gap:8px 16px;align-items:center;
 background:#f6f6f6;padding:16px;border-radius:8px}} label{{font-weight:600}}
 small{{color:#666;font-weight:normal}} input[type=text]{{width:140px}}
 button{{grid-column:2;width:120px;padding:8px;font-size:1em}}
 pre{{background:#111;color:#eee;padding:12px;border-radius:6px;overflow-x:auto;white-space:pre-wrap}}
 .err{{color:#b00}} img{{max-width:560px;border:1px solid #ddd}}
</style></head><body>
<h1>heat-mpi runner</h1>
<form method="post">
 <label>Case</label><div>
  <label><input type="radio" name="case" value="1" {c1}> 1 (four hot edges)</label>
  <label><input type="radio" name="case" value="2" {c2}> 2 (hot top and bottom)</label>
  <label><input type="radio" name="case" value="V" {cV}> V (verification)</label></div>
 <label>N <small>intervals</small></label><input type="text" name="N" value="{N}">
 <label>r <small>&alpha;&Delta;t/h&sup2; &le; 0.25</small></label><input type="text" name="r" value="{r}">
 <label>Stop after</label><div>
  <label><input type="radio" name="mode" value="steps" {msteps}> steps</label>
  <input type="text" name="steps" value="{steps}">
  <label><input type="radio" name="mode" value="T" {mT}> final time T</label>
  <input type="text" name="T" value="{T}"></div>
 <label>Decomposition</label><select name="decomp">{decomp_opts}</select>
 <label>Halo order <small>strips only</small></label><select name="halo">{halo_opts}</select>
 <label>Processes <small>(not serial)</small></label><input type="text" name="np" value="{np}">
 <label>Run on</label><div>
  <label><input type="radio" name="where" value="local" {wlocal}> this VM</label>
  <label><input type="radio" name="where" value="cluster" {wcluster}> cluster (./hosts, Tailscale)</label>
  &nbsp; map-by <select name="map">{map_opts}</select></div>
 <label>Options</label><div>
  <label><input type="checkbox" name="plot" {plot}> show heat map</label>
  <label><input type="checkbox" name="unstable" {unstable}> --allow-unstable</label></div>
 <button type="submit">Run</button>
</form>
{result}
</body></html>"""


def options(name, values, chosen):
    return "".join(f'<option value="{v}"{" selected" if v == chosen else ""}>{v}</option>'
                   for v in values)


def build_command(f, out_file):
    """Turn the form into an argument list (no shell). Raises ValueError."""
    if f["case"] not in ("1", "2", "V"):
        raise ValueError("case must be 1, 2 or V")
    N = int(f["N"])
    r = float(f["r"])
    if N < 2:
        raise ValueError("N must be at least 2")
    args = [HEAT, "--case", f["case"], "--N", str(N), "--r", repr(r)]
    if f["mode"] == "T":
        args += ["--T", repr(float(f["T"]))]
    else:
        args += ["--steps", str(int(f["steps"]))]
    if f["decomp"] not in ("serial", "strips", "blocks"):
        raise ValueError("bad decomposition")
    args += ["--decomp", f["decomp"]]
    if f["decomp"] == "strips":
        if f["halo"] not in ("shift", "pair"):
            raise ValueError("bad halo order")
        args += ["--halo", f["halo"]]
    if f["unstable"]:
        args += ["--allow-unstable"]
    if out_file:
        args += ["--out", out_file]

    if f["decomp"] == "serial":
        nproc = 1
    else:
        nproc = int(f["np"])
        if nproc < 1:
            raise ValueError("processes must be at least 1")
    mpi = ["mpirun", "-np", str(nproc)]
    if f["where"] == "cluster":
        if not os.path.exists(HOSTS):
            raise ValueError("no ./hosts file (copy hosts.example to hosts)")
        if f["map"] not in ("node", "slot"):
            raise ValueError("bad map-by")
        mpi += ["--hostfile", HOSTS, "--map-by", f["map"],
                "--mca", "oob_tcp_if_include", "tailscale0",
                "--mca", "btl_tcp_if_include", "tailscale0",
                "--mca", "btl", "tcp,self"]
    else:
        mpi += ["--oversubscribe"]
    return mpi + args


def run(f):
    esc = html.escape
    tmp = tempfile.mkdtemp(prefix="heatui-")
    out = os.path.join(tmp, "u.bin") if f["plot"] else None
    try:
        cmd = build_command(f, out)
    except ValueError as e:
        return f'<p class="err">Invalid input: {esc(str(e))}</p>'
    if not os.path.exists(HEAT):
        return f'<p class="err">{esc(HEAT)} not found. Run <code>make</code> first.</p>'
    parts = [f"<h2>Command</h2><pre>{esc(' '.join(cmd))}</pre>"]
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1800)
        text = p.stdout + (("\n" + p.stderr) if p.stderr.strip() else "")
        parts.append(f"<h2>Output (exit code {p.returncode})</h2><pre>{esc(text)}</pre>")
        line = next((l for l in p.stdout.splitlines() if l.startswith("decomp=")), "")
        if line:
            rows = "".join(f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>"
                           for k, _, v in (kv.partition("=") for kv in line.split()))
            parts.append(f"<table border=1 cellpadding=4>{rows}</table>")
        if out and p.returncode == 0 and os.path.exists(out):
            png = os.path.join(tmp, "u.png")
            title = f"case {f['case']}, N={f['N']}, {f['decomp']}"
            q = subprocess.run([sys.executable, PLOT, out, "--out", png, "--title", title]
                               + (["--symmetric"] if f["unstable"] else []),
                               capture_output=True, text=True)
            if q.returncode == 0 and os.path.exists(png):
                b64 = base64.b64encode(open(png, "rb").read()).decode()
                parts.append(f'<h2>Final field</h2><img src="data:image/png;base64,{b64}">')
            else:
                parts.append(f'<p class="err">Heat map failed (numpy/matplotlib installed?)'
                             f'<pre>{esc(q.stderr)}</pre></p>')
    except subprocess.TimeoutExpired:
        parts.append('<p class="err">Run stopped after 30 minutes.</p>')
    except FileNotFoundError as e:
        parts.append(f'<p class="err">{esc(str(e))} (is mpirun installed?)</p>')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "".join(parts)


def render(f, result=""):
    chk = lambda cond: "checked" if cond else ""
    return PAGE.format(
        c1=chk(f["case"] == "1"), c2=chk(f["case"] == "2"), cV=chk(f["case"] == "V"),
        N=html.escape(f["N"]), r=html.escape(f["r"]), steps=html.escape(f["steps"]),
        T=html.escape(f["T"]), np=html.escape(f["np"]),
        msteps=chk(f["mode"] != "T"), mT=chk(f["mode"] == "T"),
        decomp_opts=options("decomp", ["serial", "strips", "blocks"], f["decomp"]),
        halo_opts=options("halo", ["shift", "pair"], f["halo"]),
        map_opts=options("map", ["node", "slot"], f["map"]),
        wlocal=chk(f["where"] != "cluster"), wcluster=chk(f["where"] == "cluster"),
        plot=chk(f["plot"]), unstable=chk(f["unstable"]), result=result)


class Handler(BaseHTTPRequestHandler):
    def send_page(self, body):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send_page(render(dict(DEFAULTS)))

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        q = parse_qs(self.rfile.read(n).decode())
        f = dict(DEFAULTS, plot="", unstable="")       # unchecked boxes are not sent
        f.update({k: v[0].strip() for k, v in q.items() if k in DEFAULTS})
        self.send_page(render(f, run(f)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    print(f"open http://localhost:{a.port}  (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
