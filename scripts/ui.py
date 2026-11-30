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
from urllib.parse import parse_qs, urlparse
import array
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAT = os.path.join(ROOT, "build", "heat")
PLOT = os.path.join(ROOT, "scripts", "plot_field.py")
HOSTS = os.path.join(ROOT, "hosts")

DEFAULTS = {"case": "2", "N": "256", "r": "0.2", "mode": "steps", "T": "0.05",
            "steps": "500", "decomp": "serial", "halo": "shift", "np": "4",
            "where": "local", "map": "node", "plot": "on", "unstable": ""}

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>heat-mpi runner</title>
<style>
 :root{{--bg:#f4f1ec;--card:#fff;--ink:#1d1b19;--muted:#77706a;--line:#e6e0d8;
  --hot:#e4572e;--hot2:#f3a712;--code:#1e1b18}}
 *{{box-sizing:border-box}}
 body{{margin:0;font-family:"Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--ink)}}
 header{{background:linear-gradient(100deg,#2b1d16,#5a2a17 55%,var(--hot));color:#fff;padding:22px 32px}}
 header h1{{margin:0;font-size:1.5em}}
 header p{{margin:4px 0 0;opacity:.8;font-size:.92em}}
 main{{display:grid;grid-template-columns:400px 1fr;gap:24px;padding:24px 32px;max-width:1400px;margin:auto}}
 @media(max-width:900px){{main{{grid-template-columns:1fr}}}}
 .card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 22px;
  box-shadow:0 1px 3px rgba(0,0,0,.04);min-width:0}}
 .card h2{{margin:0 0 14px;font-size:1.05em}}
 .field{{margin-bottom:16px}}
 .lab{{display:block;font-size:.85em;font-weight:600;color:var(--muted);margin-bottom:6px}}
 .lab small{{font-weight:400}}
 .seg{{display:flex;flex-wrap:wrap;gap:6px}}
 .seg input{{position:absolute;opacity:0}}
 .seg label{{padding:7px 12px;border:1px solid var(--line);border-radius:8px;cursor:pointer;
  font-size:.9em;background:#faf8f5;transition:.15s}}
 .seg label:hover{{border-color:var(--hot2)}}
 .seg input:checked+label{{background:var(--hot);border-color:var(--hot);color:#fff}}
 .seg input:focus-visible+label{{outline:2px solid var(--hot2)}}
 .row{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}
 input[type=text],select{{width:100%;padding:8px 10px;border:1px solid var(--line);border-radius:8px;
  font-size:.95em;background:#fff;font-family:inherit}}
 input[type=text]:focus,select:focus{{outline:2px solid var(--hot2);border-color:transparent}}
 .checks label{{display:block;font-size:.92em;margin:4px 0;cursor:pointer}}
 .checks input{{accent-color:var(--hot)}}
 button{{width:100%;padding:12px;border:0;border-radius:10px;font-size:1em;font-weight:600;color:#fff;
  background:linear-gradient(90deg,var(--hot),var(--hot2));cursor:pointer}}
 button:hover{{filter:brightness(1.05)}} button:disabled{{opacity:.6;cursor:wait}}
 .tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin-bottom:16px}}
 .tile{{background:#faf8f5;border:1px solid var(--line);border-radius:10px;padding:10px 12px}}
 .tile .k{{font-size:.8em;color:var(--muted);font-family:Consolas,monospace}}
 .tile .v{{font-size:1.2em;font-weight:600;margin-top:2px;font-variant-numeric:tabular-nums}}
 pre{{background:var(--code);color:#f1e9e1;padding:12px 14px;border-radius:10px;overflow-x:auto;
  white-space:pre-wrap;font-size:.85em;margin:0 0 16px}}
 h3{{font-size:.78em;text-transform:uppercase;letter-spacing:.6px;color:var(--muted);margin:18px 0 8px}}
 .badge{{display:inline-block;padding:3px 10px;border-radius:20px;font-size:.8em;font-weight:600}}
 .ok{{background:#e3f4e8;color:#1f7a3a}} .bad{{background:#fde4e1;color:#b3261e}}
 .err{{background:#fde4e1;color:#b3261e;padding:10px 14px;border-radius:10px}}
 .empty{{color:var(--muted);text-align:center;padding:60px 20px}}
 .heat img{{max-width:100%;border-radius:10px;border:1px solid var(--line)}}
</style></head><body>
<header><h1>heat-mpi runner</h1>
<p>2D heat diffusion &middot; explicit 5-point stencil &middot; serial, strips and blocks</p></header>
<main>
{live}
<form method="post" class="card"
 onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Running…'">
 <h2>Full run <small style="font-weight:400;color:var(--muted)">(any size, strips/blocks, cluster)</small></h2>
 <div class="field"><span class="lab">Case</span><div class="seg">
  <input type="radio" id="c1" name="case" value="1" {c1}><label for="c1">1 &middot; four hot edges</label>
  <input type="radio" id="c2" name="case" value="2" {c2}><label for="c2">2 &middot; hot top/bottom</label>
  <input type="radio" id="cV" name="case" value="V" {cV}><label for="cV">V &middot; verification</label></div></div>
 <div class="row">
  <div class="field"><span class="lab">N <small>intervals</small></span><input type="text" name="N" value="{N}"></div>
  <div class="field"><span class="lab">r <small>&alpha;&Delta;t/h&sup2; &le; 0.25</small></span><input type="text" name="r" value="{r}"></div></div>
 <div class="field"><span class="lab">Stop after</span><div class="seg">
  <input type="radio" id="ms" name="mode" value="steps" {msteps}><label for="ms">number of steps</label>
  <input type="radio" id="mT" name="mode" value="T" {mT}><label for="mT">final time T</label></div></div>
 <div class="row">
  <div class="field"><span class="lab">Steps</span><input type="text" name="steps" value="{steps}"></div>
  <div class="field"><span class="lab">T</span><input type="text" name="T" value="{T}"></div></div>
 <div class="row">
  <div class="field"><span class="lab">Decomposition</span><select name="decomp">{decomp_opts}</select></div>
  <div class="field"><span class="lab">Halo <small>strips only</small></span><select name="halo">{halo_opts}</select></div></div>
 <div class="row">
  <div class="field"><span class="lab">Processes <small>not serial</small></span><input type="text" name="np" value="{np}"></div>
  <div class="field"><span class="lab">Map-by <small>cluster</small></span><select name="map">{map_opts}</select></div></div>
 <div class="field"><span class="lab">Run on</span><div class="seg">
  <input type="radio" id="wl" name="where" value="local" {wlocal}><label for="wl">this VM</label>
  <input type="radio" id="wc" name="where" value="cluster" {wcluster}><label for="wc">cluster (./hosts, Tailscale)</label></div></div>
 <div class="field checks">
  <label><input type="checkbox" name="plot" {plot}> Show heat map of the final field</label>
  <label><input type="checkbox" name="unstable" {unstable}> Allow unstable r &gt; 0.25 (--allow-unstable)</label></div>
 <button type="submit">Run simulation</button>
</form>
<section class="card"><h2>Results</h2>{result}</section>
</main>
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
    parts = []
    tail = [f"<h3>Command</h3><pre>{esc(' '.join(cmd))}</pre>"]
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1800)
        text = p.stdout + (("\n" + p.stderr) if p.stderr.strip() else "")
        parts.append('<p><span class="badge ok">finished</span></p>' if p.returncode == 0 else
                     f'<p><span class="badge bad">failed, exit code {p.returncode}</span></p>')
        tail.append(f"<h3>Program output</h3><pre>{esc(text)}</pre>")
        line = next((l for l in p.stdout.splitlines() if l.startswith("decomp=")), "")
        if line:
            kv = dict(x.partition("=")[::2] for x in line.split())
            shown = ["decomp", "P", "Px", "Py", "N", "steps", "dt", "T",
                     "t_total", "t_comp", "t_comm", "err_inf", "err_2h"]
            parts.append('<div class="tiles">' + "".join(
                f'<div class="tile"><div class="k">{esc(k)}</div>'
                f'<div class="v">{esc(kv[k])}{" s" if k.startswith("t_") else ""}</div></div>'
                for k in shown if k in kv) + "</div>")
        if out and p.returncode == 0 and os.path.exists(out):
            png = os.path.join(tmp, "u.png")
            title = f"case {f['case']}, N={f['N']}, {f['decomp']}"
            q = subprocess.run([sys.executable, PLOT, out, "--out", png, "--title", title]
                               + (["--symmetric"] if f["unstable"] else []),
                               capture_output=True, text=True)
            if q.returncode == 0 and os.path.exists(png):
                b64 = base64.b64encode(open(png, "rb").read()).decode()
                parts.append(f'<h3>Final field</h3><div class="heat">'
                             f'<img src="data:image/png;base64,{b64}"></div>')
            else:
                parts.append(f'<p class="err">Heat map failed (numpy/matplotlib installed?)</p>'
                             f'<pre>{esc(q.stderr)}</pre>')
    except subprocess.TimeoutExpired:
        parts.append('<p class="err">Run stopped after 30 minutes.</p>')
    except FileNotFoundError as e:
        parts.append(f'<p class="err">{esc(str(e))} (is mpirun installed?)</p>')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "".join(parts + tail)


LIVE_CMD = None          # how build/heat starts on this machine: directly, or via mpirun -np 1


def live_field(q):
    """Run the real solver (serial) for the live plate and return the field."""
    global LIVE_CMD
    try:
        case = q.get("case", "2")
        if case not in ("1", "2", "V"):
            raise ValueError("case must be 1, 2 or V")
        N = int(q.get("N", "64"))
        r = float(q.get("r", "0.2"))
        steps = int(q.get("steps", "0"))
        unstable = q.get("unstable") == "1"
        if not 4 <= N <= 512:
            raise ValueError("N must be between 4 and 512")
        if not 0 <= steps <= 1000000:
            raise ValueError("steps out of range")
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not os.path.exists(HEAT):
        return {"ok": False, "error": f"{HEAT} not found. Run make first."}
    tmp = tempfile.mkdtemp(prefix="heatlive-")
    out = os.path.join(tmp, "u.bin")
    args = [HEAT, "--case", case, "--N", str(N), "--r", repr(r), "--steps", str(steps),
            "--decomp", "serial", "--out", out] + (["--allow-unstable"] if unstable else [])
    try:
        tries = [LIVE_CMD] if LIVE_CMD is not None else [[], ["mpirun", "-np", "1"]]
        for pre in tries:
            p = subprocess.run(pre + args, cwd=ROOT, capture_output=True, text=True, timeout=120)
            if p.returncode == 0 and os.path.exists(out):
                LIVE_CMD = pre
                break
        else:
            return {"ok": False, "error": (p.stderr or p.stdout).strip()[-600:]}
        u = array.array("d")
        with open(out, "rb") as fh:
            u.frombytes(fh.read())
        if sys.byteorder != "little":
            u.byteswap()
        f32 = array.array("f", u)
        line = next((l for l in p.stdout.splitlines() if l.startswith("decomp=")), "")
        return {"ok": True, "n1": N + 1, "line": line,
                "data": base64.b64encode(f32.tobytes()).decode()}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "took longer than 2 minutes; use a smaller N or fewer steps"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


LIVE = r"""
<style>
 .live{grid-column:1/-1}
 .live h2 small{font-weight:400;color:var(--muted);font-size:.8em;margin-left:8px}
 .livegrid{display:grid;grid-template-columns:auto 1fr;gap:28px;align-items:start}
 @media(max-width:900px){.livegrid{grid-template-columns:1fr}}
 .plate{display:flex;gap:10px;align-items:stretch}
 #cv{width:min(62vw,500px);aspect-ratio:1;image-rendering:pixelated;border-radius:10px;
  border:1px solid var(--line);background:#000;cursor:crosshair}
 .cbar{display:flex;flex-direction:column;align-items:center;font-size:.75em;color:var(--muted);
  font-family:Consolas,monospace}
 #cgrad{flex:1;width:14px;border-radius:7px;margin:4px 0}
 #hover{font-family:Consolas,monospace;font-size:.85em;color:var(--muted);margin-top:8px;min-height:1.2em}
 .sl{margin-bottom:18px}
 .sl .top{display:flex;justify-content:space-between;font-size:.88em;font-weight:600;color:var(--muted);
  margin-bottom:4px}
 .sl .top b{color:var(--ink);font-family:Consolas,monospace}
 .sl input[type=range]{width:100%;accent-color:var(--hot)}
 .btns{display:flex;gap:8px;margin:6px 0 14px}
 .btns button{width:auto;padding:9px 18px}
 .btns .ghost{background:#faf8f5;color:var(--ink);border:1px solid var(--line)}
 #lstat{font-family:Consolas,monospace;font-size:.8em;color:var(--muted);word-break:break-all}
 #lstat.e{color:#b3261e}
</style>
<section class="card live">
 <h2>Live plate <small>drag a slider: the real build/heat (serial) runs again straight away</small></h2>
 <div class="livegrid">
  <div>
   <div class="plate"><canvas id="cv" width="65" height="65"></canvas>
    <div class="cbar"><span id="cmax">1</span><div id="cgrad"></div><span id="cmin">0</span></div></div>
   <div id="hover">move the mouse over the plate to read u(x, y)</div>
  </div>
  <div>
   <div class="field"><span class="lab">Case</span><div class="seg">
    <input type="radio" id="l1" name="lcase" value="1"><label for="l1">1 &middot; four hot edges</label>
    <input type="radio" id="l2" name="lcase" value="2" checked><label for="l2">2 &middot; hot top/bottom</label>
    <input type="radio" id="lV" name="lcase" value="V"><label for="lV">V &middot; verification</label></div></div>
   <div class="sl"><div class="top"><span>N (intervals)</span><b id="vN"></b></div>
    <input type="range" id="sN" min="8" max="256" step="8" value="64"></div>
   <div class="sl"><div class="top"><span>r = &alpha;&Delta;t/h&sup2;</span><b id="vr"></b></div>
    <input type="range" id="sr" min="0.01" max="0.25" step="0.005" value="0.2"></div>
   <div class="sl"><div class="top"><span>Time t</span><b id="vt"></b></div>
    <input type="range" id="st" min="0" max="0.2" step="0.0005" value="0.02"></div>
   <div class="sl"><div class="top"><span>Steps</span><b id="vs"></b></div>
    <input type="range" id="ss" min="0" max="1000" step="1" value="0"></div>
   <div class="checks field"><label><input type="checkbox" id="lu">
    Allow unstable r up to 0.5 (watch it blow up)</label></div>
   <div class="btns"><button type="button" id="play">&#9654; Play</button>
    <button type="button" class="ghost" id="reset">Reset to t = 0</button></div>
   <div id="lstat">starting&hellip;</div>
  </div>
 </div>
</section>
<script>
(function(){
 const $=id=>document.getElementById(id);
 const cv=$("cv"), ctx=cv.getContext("2d");
 const TMAX=0.2;
 let steps=0, busy=false, pending=false, playing=false, last=null;
 // colour maps
 function lut(stops){const t=[];for(let k=0;k<256;k++){const x=k/255;let a=0;
   while(a<stops.length-2&&x>stops[a+1][0])a++;const [x0,c0]=stops[a],[x1,c1]=stops[a+1];
   const f=(x-x0)/(x1-x0);t.push(c0.map((v,i)=>Math.round(v+f*(c1[i]-v))));}return t;}
 const INF=lut([[0,[0,0,4]],[.25,[87,16,110]],[.5,[188,55,84]],[.75,[249,142,9]],[1,[252,255,164]]]);
 const DIV=lut([[0,[33,102,172]],[.5,[247,247,247]],[1,[178,24,43]]]);
 const grad=t=>"linear-gradient(to top,"+[0,.25,.5,.75,1].map(x=>"rgb("+t[Math.round(x*255)]+")").join(",")+")";
 const N=()=>+$("sN").value, R=()=>+$("sr").value;
 const kase=()=>document.querySelector("input[name=lcase]:checked").value;
 const dt=()=>R()/(N()*N());
 function syncFromTime(){steps=Math.round(+$("st").value/dt());labels();}
 function labels(){
  const smax=Math.round(TMAX/dt());$("ss").max=smax;$("ss").value=steps;
  $("st").value=Math.min(TMAX,steps*dt());
  $("vN").textContent=N()+"  ("+(N()+1)+"² nodes)";$("vr").textContent=R().toFixed(3);
  $("vt").textContent=(steps*dt()).toFixed(4);$("vs").textContent=steps+" / "+smax;
 }
 function request(){
  if(busy){pending=true;return;}
  busy=true;pending=false;
  const q=new URLSearchParams({case:kase(),N:N(),r:R(),steps:steps,unstable:$("lu").checked?1:0});
  const t0=performance.now();
  fetch("/field?"+q).then(r=>r.json()).then(d=>{
   if(!d.ok){$("lstat").className="e";$("lstat").textContent=d.error;playing=false;setPlay();return;}
   draw(d);$("lstat").className="";
   $("lstat").textContent=Math.round(performance.now()-t0)+" ms · "+d.line;
  }).catch(e=>{$("lstat").className="e";$("lstat").textContent=String(e);playing=false;setPlay();})
  .finally(()=>{busy=false;if(pending)request();else if(playing)setTimeout(advance,30);});
 }
 function draw(d){
  const b=atob(d.data),bytes=new Uint8Array(b.length);for(let i=0;i<b.length;i++)bytes[i]=b.charCodeAt(i);
  const u=new Float32Array(bytes.buffer),n=d.n1;last={u,n};
  let lo=Infinity,hi=-Infinity;for(const v of u){if(v<lo)lo=v;if(v>hi)hi=v;}
  const wild=!(lo>=-1e-9&&hi<=1+1e-9);
  let map=INF,a=0,b2=1;
  if(wild){const m=Math.max(Math.abs(lo),Math.abs(hi))||1;map=DIV;a=-m;b2=m;}
  cv.width=n;cv.height=n;const img=ctx.createImageData(n,n);
  for(let j=0;j<n;j++)for(let i=0;i<n;i++){
   let v=u[j*n+i];let k=isFinite(v)?Math.round((v-a)/(b2-a)*255):255;k=k<0?0:k>255?255:k;
   const c=map[k],p=((n-1-j)*n+i)*4;img.data[p]=c[0];img.data[p+1]=c[1];img.data[p+2]=c[2];img.data[p+3]=255;}
  ctx.putImageData(img,0,0);
  $("cgrad").style.background=grad(map);
  $("cmax").textContent=+b2.toPrecision(3);$("cmin").textContent=+a.toPrecision(3);
 }
 cv.addEventListener("mousemove",e=>{if(!last)return;const n=last.n;
  const i=Math.min(n-1,Math.floor(e.offsetX/cv.clientWidth*n));
  const j=Math.min(n-1,n-1-Math.floor(e.offsetY/cv.clientHeight*n));
  $("hover").textContent="x = "+(i/(n-1)).toFixed(3)+"   y = "+(j/(n-1)).toFixed(3)+"   u = "+last.u[j*n+i].toPrecision(5);});
 function setPlay(){$("play").innerHTML=playing?"&#10074;&#10074; Pause":"&#9654; Play";}
 function advance(){
  const smax=Math.round(TMAX/dt());
  if(steps>=smax){playing=false;setPlay();return;}
  steps=Math.min(smax,steps+Math.max(1,Math.round(smax/120)));labels();request();
 }
 $("play").onclick=()=>{playing=!playing;setPlay();if(playing){
   if(steps>=Math.round(TMAX/dt()))steps=0;advance();}};
 $("reset").onclick=()=>{playing=false;setPlay();steps=0;labels();request();};
 $("st").oninput=()=>{syncFromTime();request();};
 $("ss").oninput=()=>{steps=+$("ss").value;labels();request();};
 const keepTime=()=>{const t=+$("st").value;steps=Math.round(t/dt());labels();request();};
 $("sN").oninput=keepTime;$("sr").oninput=keepTime;
 $("lu").onchange=()=>{const t=+$("st").value;$("sr").max=$("lu").checked?0.5:0.25;
   steps=Math.round(t/dt());labels();request();};
 document.querySelectorAll("input[name=lcase]").forEach(x=>x.onchange=request);
 syncFromTime();request();
})();
</script>
"""


EMPTY = '<p class="empty">Choose the settings and click <b>Run simulation</b>.</p>'


def render(f, result=EMPTY):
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
        plot=chk(f["plot"]), unstable=chk(f["unstable"]), result=result, live=LIVE)


class Handler(BaseHTTPRequestHandler):
    def send_page(self, body):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/field":
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            data = json.dumps(live_field(q)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_page(render(dict(DEFAULTS)))

    def log_message(self, fmt, *args):              # keep the terminal quiet
        if "/field" not in (args[0] if args else ""):
            super().log_message(fmt, *args)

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
