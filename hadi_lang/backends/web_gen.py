import os, re, html, json, shutil
from urllib.parse import quote
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from hadi_lang.frontend.normalizer import normalize_line, clean_var_name
from hadi_lang.frontend.parser import parse_file
from hadi_lang.backends.llvm_gen import build_wasm

WASM_RUNTIME_JS = r"""
  <div id="hadi-toast" style="position:fixed;bottom:14px;left:14px;background:#0f172a;color:#4ade80;padding:10px 16px;border-radius:12px;font-size:13px;box-shadow:0 8px 24px rgba(0,0,0,0.22);opacity:0;transition:opacity .25s;pointer-events:none;z-index:99;"></div>
  <script>
    let HADI_STATES = __STATE_NAMES__;
    let HADI_STRINGS = __STRINGS__;
    let hadiWasm = null;

    function showToast(msg, isErr) {
      const t = document.getElementById('hadi-toast');
      if (!t) return;
      t.textContent = msg;
      t.style.color = isErr ? '#f87171' : '#4ade80';
      t.style.opacity = '1';
      clearTimeout(window._ht);
      window._ht = setTimeout(() => t.style.opacity = '0', 2200);
    }

    function hadiReadStates() {
      const snap = {};
      if (!hadiWasm) return snap;
      HADI_STATES.forEach((name, idx) => {
        const fn = hadiWasm['hadi_get_' + idx];
        if (fn) snap[name] = fn();
      });
      return snap;
    }

    function hadiSyncUI() {
      if (!hadiWasm) return;
      HADI_STATES.forEach((name, idx) => {
        const fn = hadiWasm['hadi_get_' + idx];
        if (!fn) return;
        const val = fn();
        document.querySelectorAll('[data-hadi-state="' + name + '"]').forEach(el => {
          el.textContent = val;
        });
      });
    }

    function hadiTrigger(eventIdx) {
      if (window.__HADI_EDIT_MODE__) return;
      if (!hadiWasm) return;
      const fn = hadiWasm['hadi_event_' + eventIdx];
      if (fn) {
        fn();
        hadiSyncUI();
      }
    }

    async function hadiLoadWasm(url, prevSnapshot) {
      const resp = await fetch(url, { cache: 'no-store' });
      const bytes = await resp.arrayBuffer();
      const imports = {
        env: {
          hadi_web_log_num: (n) => showToast('نتیجه: ' + n, false),
          hadi_web_log_str: (id) => showToast(HADI_STRINGS[id] || '', false)
        }
      };
      const { instance } = await WebAssembly.instantiate(bytes, imports);
      hadiWasm = instance.exports;
      if (hadiWasm.hadi_init) hadiWasm.hadi_init();
      if (prevSnapshot) {
        HADI_STATES.forEach((name, idx) => {
          if (Object.prototype.hasOwnProperty.call(prevSnapshot, name)) {
            const setFn = hadiWasm['hadi_set_' + idx];
            if (setFn) setFn(prevSnapshot[name]);
          }
        });
      }
      hadiSyncUI();
    }

    if (HADI_STATES.length > 0 || __HAS_EVENTS__) {
      hadiLoadWasm('__WASM_URL__', null).catch(e => showToast('خطا در بارگذاری WebAssembly: ' + e.message, true));
    }
  </script>
"""

HOT_RELOAD_JS = r"""
  <script>
    let curVer = null;
    setInterval(async () => {
      try {
        const res = await fetch('/__hadi_hot', { cache: 'no-store' });
        const data = await res.json();
        if (curVer === null) { curVer = data.version; return; }
        if (data.version !== curVer) {
          curVer = data.version;
          if (data.ok) {
            const saved = hadiReadStates();
            document.title = data.title;
            document.getElementById('hadi-root').innerHTML = data.html;
            HADI_STATES = data.states;
            HADI_STRINGS = data.strings;
            if (data.has_wasm) {
              await hadiLoadWasm('/__hadi_app.wasm?v=' + encodeURIComponent(data.version), saved);
            }
            showToast('تغییرات زنده با حفظ وضعیت اعمال شد (Hot Reload)', false);
          } else {
            showToast(data.error, true);
          }
        }
      } catch (e) {}
    }, 500);
  </script>
"""

STUDIO_EDIT_JS = r"""
  <style>
    body.hadi-edit-on [data-hadi-el] { cursor: pointer !important; position: relative; transition: outline .12s, box-shadow .12s; }
    body.hadi-edit-on [data-hadi-el]:hover { outline: 2px dashed #3b82f6; outline-offset: 3px; }
    body.hadi-edit-on [data-hadi-el].hadi-selected { outline: 3px solid #2563eb !important; outline-offset: 3px; box-shadow: 0 0 0 6px rgba(37,99,235,0.14); }
  </style>
  <script>
    window.__HADI_EDIT_MODE__ = __EDIT_INITIAL__;
    if (window.__HADI_EDIT_MODE__) document.body.classList.add('hadi-edit-on');

    function clearSel() {
      document.querySelectorAll('.hadi-selected').forEach(el => el.classList.remove('hadi-selected'));
    }

    function restoreSel(sel) {
      clearSel();
      if (!sel || !window.__HADI_EDIT_MODE__) return;
      let q = '[data-hadi-el="' + sel.el + '"]';
      if (sel.sec !== null && sel.sec !== undefined) q += '[data-sec="' + sel.sec + '"]';
      if (sel.col) q += '[data-col="' + sel.col + '"]';
      if (sel.idx !== null && sel.idx !== undefined) q += '[data-idx="' + sel.idx + '"]';
      const el = document.querySelector(q);
      if (el) el.classList.add('hadi-selected');
    }

    document.addEventListener('click', function(e) {
      if (!window.__HADI_EDIT_MODE__) return;
      const target = e.target.closest('[data-hadi-el]');
      if (!target) return;
      e.preventDefault();
      e.stopPropagation();
      clearSel();
      target.classList.add('hadi-selected');
      window.parent.postMessage({
        type: 'hadi-select',
        el: target.getAttribute('data-hadi-el'),
        sec: target.hasAttribute('data-sec') ? Number(target.getAttribute('data-sec')) : null,
        col: target.getAttribute('data-col') || null,
        idx: target.hasAttribute('data-idx') ? Number(target.getAttribute('data-idx')) : null,
        kind: target.getAttribute('data-kind') || null
      }, '*');
    }, true);

    window.addEventListener('message', async function(e) {
      if (!e.data) return;
      if (e.data.type === 'hadi-set-edit-mode') {
        window.__HADI_EDIT_MODE__ = !!e.data.enabled;
        document.body.classList.toggle('hadi-edit-on', window.__HADI_EDIT_MODE__);
        if (!window.__HADI_EDIT_MODE__) clearSel();
      }
      if (e.data.type === 'hadi-patch') {
        const root = document.getElementById('hadi-root');
        if (!root) return;
        const saved = typeof hadiReadStates === 'function' ? hadiReadStates() : null;
        if (e.data.title) document.title = e.data.title;
        root.innerHTML = e.data.html || '';
        if (e.data.states) HADI_STATES = e.data.states;
        if (e.data.strings) HADI_STRINGS = e.data.strings;
        if (e.data.has_wasm && e.data.wasm_changed && e.data.wasm_url && typeof hadiLoadWasm === 'function') {
          await hadiLoadWasm(e.data.wasm_url, saved);
        } else if (typeof hadiSyncUI === 'function') {
          hadiSyncUI();
        }
        restoreSel(e.data.selected);
      }
    });

    window.parent.postMessage({ type: 'hadi-ready' }, '*');
  </script>
"""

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

def _interpolate_states(text: str, state_set):
    escaped = html.escape(text)
    def repl(m):
        vname = clean_var_name(m.group(1))
        if vname in state_set:
            return f'<span class="hadi-state" data-hadi-state="{html.escape(vname)}">0</span>'
        return m.group(0)
    return re.sub(r"\{([^{}]+)\}", repl, escaped)

def _render_item(item, base_dir, out_dir, state_set, event_map, studio_attrs="", asset_prefix=""):
    if item.kind == "img":
        if out_dir and item.src:
            local = os.path.normpath(os.path.join(base_dir, item.src))
            if os.path.isfile(local):
                shutil.copy2(local, os.path.join(out_dir, os.path.basename(local)))
        fb = _placeholder_svg(item.src, item.w, item.h)
        src_val = item.src
        if asset_prefix and src_val and not src_val.startswith(("http://", "https://", "data:", "/")):
            src_val = asset_prefix + src_val.lstrip("./")
        return (
            f'<img class="hadi-img" src="{html.escape(src_val)}" width="{item.w}" height="{item.h}" '
            f'style="width:{item.w}px;max-width:100%;height:auto;aspect-ratio:{item.w}/{item.h};" '
            f'alt="تصویر" onerror="this.onerror=null;this.src=\'{fb}\';"{studio_attrs}>'
        )
    if item.kind == "h2":
        return f'<h2 class="hadi-title"{studio_attrs}>{_interpolate_states(item.text, state_set)}</h2>'
    if item.kind == "p":
        return f'<p class="hadi-text"{studio_attrs}>{_interpolate_states(item.text, state_set)}</p>'
    if item.kind == "button":
        norm_lbl = normalize_line(item.text)
        ev_idx = event_map.get(norm_lbl)
        ev_attr = f' onclick="hadiTrigger({ev_idx})"' if ev_idx is not None else ""
        return f'<button class="hadi-btn" style="background:{item.color};"{ev_attr}{studio_attrs}>{_interpolate_states(item.text, state_set)}</button>'
    if item.kind == "divider":
        thick = max(1, min(20, int(item.h or 2)))
        return (
            f'<div class="hadi-divider-wrap" style="width:100%;padding:8px 0;"{studio_attrs}>'
            f'<hr style="border:none;border-top:{thick}px solid {html.escape(item.color)};margin:0;width:100%;">'
            f'</div>'
        )
    return ""

def render_body(prog, base_dir, out_dir=None, studio_mode=False, asset_prefix=""):
    state_set = {st.name for st in prog.web_states}
    event_map = {ev.button_label: idx for idx, ev in enumerate(prog.web_events)}
    t_attr = ' data-hadi-el="title"' if studio_mode else ""
    parts = [f'<h1 class="page-header"{t_attr}>{_interpolate_states(prog.page_title, state_set)}</h1>']
    for sec_idx, sec in enumerate(prog.web_sections):
        sec_attr = f' data-hadi-el="section" data-sec="{sec_idx}"' if studio_mode else ""
        if getattr(sec, "kind", "section") == "divider":
            thick = max(1, min(20, int(sec.h or 2)))
            parts.append(
                f'<div class="hadi-full-divider" style="width:{sec.w}px;max-width:100%;padding:8px 0;"{sec_attr}>'
                f'<hr style="border:none;border-top:{thick}px solid {html.escape(sec.bg)};margin:0;width:100%;">'
                f'</div>'
            )
            continue
        cols = []
        for cname in ("right", "center", "left"):
            items = getattr(sec, cname)
            if items:
                rendered_items = []
                for item_idx, x in enumerate(items):
                    s_attr = (
                        f' data-hadi-el="item" data-sec="{sec_idx}" data-col="{cname}" '
                        f'data-idx="{item_idx}" data-kind="{x.kind}"'
                        if studio_mode else ""
                    )
                    rendered_items.append(_render_item(x, base_dir, out_dir, state_set, event_map, s_attr, asset_prefix))
                cols.append(f'<div class="hadi-col hadi-{cname}">' + "\n".join(rendered_items) + "</div>")
        min_h = f"min-height:{sec.h}px;" if sec.h and sec.h > 0 else ""
        parts.append(
            f'<section class="hadi-section" style="width:{sec.w}px;{min_h}background:{sec.bg};"{sec_attr}>'
            + "".join(cols) + "</section>"
        )
    return "\n".join(parts)

def render_full_page(
    prog, base_dir, state_names, web_strings, wasm_url,
    out_dir=None, dev_mode=False, studio_mode=False, studio_edit=True, asset_prefix=""
):
    body_html = render_body(prog, base_dir, out_dir, studio_mode=studio_mode, asset_prefix=asset_prefix)
    has_wasm = bool(prog.web_states or prog.web_events)
    runtime_js = ""
    if has_wasm or dev_mode or studio_mode:
        runtime_js = (
            WASM_RUNTIME_JS
            .replace("__STATE_NAMES__", json.dumps(state_names, ensure_ascii=False))
            .replace("__STRINGS__", json.dumps(web_strings, ensure_ascii=False))
            .replace("__HAS_EVENTS__", "true" if prog.web_events else "false")
            .replace("__WASM_URL__", wasm_url)
        )
    hot_js = HOT_RELOAD_JS if dev_mode else ""
    studio_js = STUDIO_EDIT_JS.replace("__EDIT_INITIAL__", "true" if studio_edit else "false") if studio_mode else ""
    wasm_badge = " | موتور WebAssembly (LLVM) فعال" if has_wasm else ""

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
    .page-header {{ margin:0; font-size:1.7rem; color:#1e293b; text-align:center; padding:4px 10px; border-radius:10px; }}
    .hadi-section {{ max-width:100%; padding:24px; border-radius:16px; box-shadow:0 10px 30px rgba(0,0,0,0.08); display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:24px; }}
    .hadi-col {{ flex:1 1 220px; }}
    .hadi-center {{ text-align:center; }}
    .hadi-img {{ display:block; object-fit:contain; border-radius:12px; background:#fff; }}
    .hadi-title {{ margin:0 0 12px 0; font-size:1.5rem; color:#0f172a; border-radius:8px; }}
    .hadi-text {{ margin:0 0 16px 0; line-height:1.9; font-size:1.05rem; color:#475569; border-radius:8px; }}
    .hadi-state {{ display:inline-block; background:#e2e8f0; color:#0f172a; font-weight:bold; padding:1px 8px; border-radius:8px; margin:0 2px; }}
    .hadi-btn {{ border:none; color:#fff; padding:12px 20px; margin:4px 0 4px 8px; border-radius:10px; font-family:inherit; font-size:0.98rem; cursor:pointer; transition:transform .12s, opacity .15s; }}
    .hadi-btn:active {{ transform:scale(0.96); opacity:0.9; }}
    .hadi-badge {{ font-size:0.82rem; color:#64748b; text-align:center; }}
  </style>
</head>
<body>
  <div id="hadi-root">{body_html}</div>
  <footer class="hadi-badge">زبان برنامه‌نویسی هادی — نسخه 0.7.3{wasm_badge}</footer>{runtime_js}{hot_js}{studio_js}
</body>
</html>"""

def build_web(prog, src_path, out_dir="dist"):
    os.makedirs(out_dir, exist_ok=True)
    base_dir = os.path.dirname(os.path.abspath(src_path))
    has_wasm = bool(prog.web_states or prog.web_events)
    ll_path, wasm_path = None, None
    state_names, web_strings = [], []

    if has_wasm:
        ll_path, wasm_path, state_names, web_strings = build_wasm(
            prog, os.path.join(out_dir, "app.wasm"), work_dir="build"
        )

    out_file = os.path.join(out_dir, "index.html")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(render_full_page(prog, base_dir, state_names, web_strings, "app.wasm", out_dir=out_dir, dev_mode=False))
    return out_file, ll_path, wasm_path

class _ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True

def serve_dev(src_path, port=8080):
    base_dir = os.path.dirname(os.path.abspath(src_path))
    dev_wasm = os.path.join(base_dir, "build", "dev_app.wasm")
    cache = {"ver": None, "prog": None, "states": [], "strings": [], "has_wasm": False}

    def rebuild_if_needed():
        ver = os.path.getmtime(src_path)
        if cache["ver"] == ver and cache["prog"] is not None:
            return ver
        prog = parse_file(src_path)
        has_wasm = bool(prog.web_states or prog.web_events)
        states, strings = [], []
        if has_wasm:
            _, _, states, strings = build_wasm(prog, dev_wasm, work_dir=os.path.join(base_dir, "build"))
        cache.update({"ver": ver, "prog": prog, "states": states, "strings": strings, "has_wasm": has_wasm})
        return ver

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            path_only = self.path.split("?", 1)[0]

            if path_only == "/__hadi_hot":
                try:
                    ver = rebuild_if_needed()
                    prog = cache["prog"]
                    payload = {
                        "version": ver,
                        "ok": True,
                        "title": prog.page_title,
                        "html": render_body(prog, base_dir),
                        "states": cache["states"],
                        "strings": cache["strings"],
                        "has_wasm": cache["has_wasm"],
                    }
                except Exception as e:
                    payload = {"version": os.path.getmtime(src_path), "ok": False, "error": str(e)}
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(data)
                return

            if path_only == "/__hadi_app.wasm":
                if os.path.isfile(dev_wasm):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/wasm")
                    self.end_headers()
                    with open(dev_wasm, "rb") as f:
                        self.wfile.write(f.read())
                    return
                self.send_response(404)
                self.end_headers()
                return

            if path_only in ("/", "/index.html"):
                ver = rebuild_if_needed()
                page = render_full_page(
                    cache["prog"], base_dir, cache["states"], cache["strings"],
                    f"/__hadi_app.wasm?v={ver}", dev_mode=True
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page)
                return

            rel = path_only.lstrip("/")
            cand = os.path.normpath(os.path.join(base_dir, rel))
            if os.path.isfile(cand):
                self.send_response(200)
                self.end_headers()
                with open(cand, "rb") as f:
                    self.wfile.write(f.read())
                return

            self.send_response(404)
            self.end_headers()

    rebuild_if_needed()
    print(f"سرور زنده هادی (Hot Reload + WebAssembly) روی http://localhost:{port} روشن شد.")
    print("هر تغییری در فایل .Hadi ذخیره کنی، بدون پریدن وضعیت سبد خرید در لحظه اعمال می‌شود.")
    print("برای توقف: Ctrl + C")
    httpd = _ReusableServer(("0.0.0.0", port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nسرور زنده وب هادی با موفقیت متوقف شد.")
    finally:
        httpd.server_close()
