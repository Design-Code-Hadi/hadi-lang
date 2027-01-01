import os, html, json, shutil
from urllib.parse import quote
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from hadi_lang.frontend.parser import parse_file

def _placeholder_svg(label, w, h):
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<rect width="{w}" height="{h}" fill="#f1f5f9" rx="16"/>'
        f'<rect x="16" y="16" width="{max(w-32,10)}" height="{max(h-32,10)}" fill="none" stroke="#94a3b8" stroke-width="4" stroke-dasharray="12 8" rx="12"/>'
        f'<text x="50%" y="46%" font-family="sans-serif" font-size="24" fill="#334155" text-anchor="middle">{html.escape(label)}</text>'
        f'<text x="50%" y="56%" font-family="sans-serif" font-size="18" fill="#64748b" text-anchor="middle">{w} × {h}</text>'
        f'</svg>'
    )
    return "data:image/svg+xml;charset=utf-8," + quote(svg)

def _render_item(item, base_dir, out_dir):
    if item.kind == "img":
        if out_dir and item.src:
            local = os.path.normpath(os.path.join(base_dir, item.src))
            if os.path.isfile(local):
                shutil.copy2(local, os.path.join(out_dir, os.path.basename(local)))
        fb = _placeholder_svg(item.src, item.w, item.h)
        return (
            f'<img class="hadi-img" src="{html.escape(item.src)}" width="{item.w}" height="{item.h}" '
            f'style="width:{item.w}px;max-width:100%;height:auto;aspect-ratio:{item.w}/{item.h};" '
            f'alt="تصویر" onerror="this.onerror=null;this.src=\'{fb}\';">'
        )
    if item.kind == "h2":
        return f'<h2 class="hadi-title">{html.escape(item.text)}</h2>'
    if item.kind == "p":
        return f'<p class="hadi-text">{html.escape(item.text)}</p>'
    if item.kind == "button":
        return f'<button class="hadi-btn" style="background:{item.color};">{html.escape(item.text)}</button>'
    return ""

def render_body(prog, base_dir, out_dir=None):
    parts = [f'<h1 class="page-header">{html.escape(prog.page_title)}</h1>']
    for sec in prog.web_sections:
        cols = []
        for cname in ("right", "center", "left"):
            items = getattr(sec, cname)
            if items:
                inner = "\n".join(_render_item(x, base_dir, out_dir) for x in items)
                cols.append(f'<div class="hadi-col hadi-{cname}">{inner}</div>')
        parts.append(
            f'<section class="hadi-section" style="width:{sec.w}px;min-height:{sec.h}px;background:{sec.bg};">'
            + "".join(cols) + "</section>"
        )
    return "\n".join(parts)

def render_full_page(prog, base_dir, out_dir=None, dev_mode=False):
    body_html = render_body(prog, base_dir, out_dir)
    hot_js = ""
    if dev_mode:
        hot_js = """
  <div id="hadi-toast" style="position:fixed;bottom:14px;left:14px;background:#0f172a;color:#4ade80;padding:8px 14px;border-radius:10px;font-size:13px;opacity:0;transition:opacity .25s;pointer-events:none;">Hot Reload آماده است</div>
  <script>
    let curVer = null;
    const toast = document.getElementById('hadi-toast');
    function showToast(msg, isErr) {
      toast.textContent = msg;
      toast.style.color = isErr ? '#f87171' : '#4ade80';
      toast.style.opacity = '1';
      clearTimeout(window._ht);
      window._ht = setTimeout(() => toast.style.opacity = '0', 1800);
    }
    setInterval(async () => {
      try {
        const res = await fetch('/__hadi_hot', { cache: 'no-store' });
        const data = await res.json();
        if (curVer === null) { curVer = data.version; return; }
        if (data.version !== curVer) {
          curVer = data.version;
          if (data.ok) {
            document.title = data.title;
            document.getElementById('hadi-root').innerHTML = data.html;
            showToast('تغییرات زنده اعمال شد (Hot Reload)', false);
          } else {
            showToast(data.error, true);
          }
        }
      } catch (e) {}
    }, 450);
  </script>"""

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(prog.page_title)}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin:0; padding:24px 16px; font-family:Tahoma, system-ui, sans-serif; background:#f1f5f9; color:#0f172a; display:flex; flex-direction:column; align-items:center; gap:20px; }}
    #hadi-root {{ width:100%; display:flex; flex-direction:column; align-items:center; gap:20px; }}
    .page-header {{ margin:0; font-size:1.8rem; color:#1e293b; }}
    .hadi-section {{ max-width:100%; padding:24px; border-radius:16px; box-shadow:0 10px 30px rgba(0,0,0,0.08); display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:24px; }}
    .hadi-col {{ flex:1 1 220px; }}
    .hadi-center {{ text-align:center; }}
    .hadi-img {{ display:block; object-fit:contain; border-radius:12px; background:#fff; }}
    .hadi-title {{ margin:0 0 12px 0; font-size:1.5rem; color:#0f172a; }}
    .hadi-text {{ margin:0 0 16px 0; line-height:1.8; font-size:1.05rem; color:#475569; }}
    .hadi-btn {{ border:none; color:#fff; padding:12px 22px; border-radius:10px; font-family:inherit; font-size:1rem; cursor:pointer; }}
    .hadi-badge {{ font-size:0.85rem; color:#64748b; }}
  </style>
</head>
<body>
  <div id="hadi-root">{body_html}</div>
  <footer class="hadi-badge">زبان برنامه‌نویسی هادی — نسخه 0.4</footer>{hot_js}
</body>
</html>"""

def build_web(prog, src_path, out_dir="dist"):
    os.makedirs(out_dir, exist_ok=True)
    base_dir = os.path.dirname(os.path.abspath(src_path))
    out_file = os.path.join(out_dir, "index.html")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(render_full_page(prog, base_dir, out_dir, dev_mode=False))
    return out_file

class _ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True

def serve_dev(src_path, port=8080):
    base_dir = os.path.dirname(os.path.abspath(src_path))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if self.path == "/__hadi_hot":
                ver = os.path.getmtime(src_path)
                try:
                    prog = parse_file(src_path)
                    payload = {"version": ver, "ok": True, "title": prog.page_title, "html": render_body(prog, base_dir)}
                except Exception as e:
                    payload = {"version": ver, "ok": False, "error": str(e)}
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(data)
                return

            if self.path in ("/", "/index.html"):
                prog = parse_file(src_path)
                page = render_full_page(prog, base_dir, dev_mode=True).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page)
                return

            rel = self.path.lstrip("/")
            cand = os.path.normpath(os.path.join(base_dir, rel))
            if os.path.isfile(cand):
                self.send_response(200)
                self.end_headers()
                with open(cand, "rb") as f:
                    self.wfile.write(f.read())
                return

            self.send_response(404)
            self.end_headers()

    print(f"سرور زنده هادی (Hot Reload) روی http://localhost:{port} روشن شد.")
    print("هر تغییری در فایل .Hadi ذخیره کنی، در کسری از ثانیه در مرورگر اعمال می‌شود.")
    print("برای توقف: Ctrl + C")
    _ReusableServer(("0.0.0.0", port), Handler).serve_forever()
