import os, re, html, json, time, subprocess
from urllib.parse import unquote
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from hadi_lang.ir.nodes import HadiProgram

class _ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True

def _parse_multipart(content_type: str, body: bytes):
    m = re.search(r"boundary=([^;]+)", content_type or "")
    if not m:
        return None, None
    boundary = m.group(1).strip().strip('"').encode("utf-8")
    delim = b"--" + boundary
    for part in body.split(delim):
        if b"filename=" not in part:
            continue
        sep = part.find(b"\r\n\r\n")
        if sep == -1:
            continue
        header_txt = part[:sep].decode("utf-8", errors="ignore")
        fn_m = re.search(r'filename="([^"]+)"', header_txt)
        if not fn_m:
            continue
        data = part[sep + 4:]
        if data.endswith(b"\r\n"):
            data = data[:-2]
        return fn_m.group(1), data
    return None, None

def _safe_split_filename(raw_fn: str):
    base, ext = os.path.splitext(os.path.basename(raw_fn))
    safe_base = re.sub(r"[^a-zA-Z0-9_\-]", "", base) or f"img_{int(time.time())}"
    safe_ext = re.sub(r"[^a-zA-Z0-9]", "", ext.lstrip(".")).lower() or "bin"
    return safe_base, safe_ext

def _render_dashboard(srv):
    links = " &nbsp; ".join(
        f'<a href="{html.escape(r.path)}">{html.escape(r.path)}</a>' for r in srv.routes
    )
    up_html = ""
    if srv.upload_rules:
        u = srv.upload_rules[0]
        up_html = f"""
        <hr>
        <p><b>آپلود و تبدیل خودکار به WebP (کیفیت {u.quality}%):</b></p>
        <input type="file" id="f" accept="image/*">
        <button onclick="up()">آپلود و پردازش تصویر</button>
        <div id="res"></div>
        <script>
          async function up() {{
            const f = document.getElementById('f').files[0];
            if (!f) return;
            const fd = new FormData();
            fd.append('file', f);
            const r = await fetch({json.dumps(u.path, ensure_ascii=False)}, {{ method: 'POST', body: fd }});
            const d = await r.json();
            const b = document.getElementById('res');
            b.style.display = 'block';
            b.innerHTML = '<b>' + d.message + '</b><br>فایل نهایی: ' + d.file
              + '<br>حجم قبلی: ' + d.original_bytes + ' بایت | حجم جدید: ' + d.final_bytes + ' بایت'
              + (d.url ? '<br><img src="' + d.url + '">' : '');
          }}
        </script>"""
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>سرور زنده زبان هادی</title>
<style>
  body{{font-family:Tahoma,sans-serif;background:#f1f5f9;color:#0f172a;margin:0;padding:24px 16px;display:flex;justify-content:center}}
  .card{{background:#fff;max-width:560px;width:100%;padding:24px;border-radius:16px;box-shadow:0 10px 30px rgba(0,0,0,.08)}}
  h1{{margin:0 0 10px;font-size:1.4rem}}
  .badge{{display:inline-block;background:#dbeafe;color:#1e40af;padding:4px 10px;border-radius:8px;font-size:.82rem;margin-bottom:14px}}
  input,button{{width:100%;padding:12px;border-radius:10px;font-family:inherit;font-size:1rem;box-sizing:border-box}}
  button{{background:#16a34a;color:#fff;border:none;cursor:pointer;margin-top:10px}}
  #res{{margin-top:16px;background:#f8fafc;padding:12px;border-radius:10px;line-height:1.8;font-size:.92rem;display:none}}
  img{{max-width:100%;border-radius:10px;margin-top:10px}} a{{color:#2563eb;text-decoration:none}}
</style></head><body>
<div class="card">
  <h1>سرور زبان برنامه‌نویسی هادی</h1>
  <div class="badge">حالت توسعه زنده (Dev Server) — پورت {srv.port}</div>
  {"<p><b>مسیرهای فعال:</b> " + links + "</p>" if links else ""}
  {up_html}
</div></body></html>"""

def serve_dev_server(prog: HadiProgram, port_override=None):
    if prog.server is None:
        raise RuntimeError("هیچ «بخش سرور:» در این فایل تعریف نشده است!")
    srv = prog.server
    port = port_override or srv.port
    route_map = {r.path: r for r in srv.routes}
    upload_map = {u.path: u for u in srv.upload_rules}
    os.makedirs("uploads", exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, status, ctype, data: bytes):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = unquote(self.path.split("?", 1)[0])
            if path == "/":
                self._send(200, "text/html; charset=utf-8", _render_dashboard(srv).encode("utf-8"))
                return
            if path in route_map:
                r = route_map[path]
                ct = "application/json; charset=utf-8" if r.is_json else "text/plain; charset=utf-8"
                self._send(200, ct, r.response_text.encode("utf-8"))
                return
            if path.startswith("/uploads/"):
                fname = os.path.basename(path[len("/uploads/"):])
                fpath = os.path.join("uploads", fname)
                if os.path.isfile(fpath):
                    ct = "image/webp" if fname.endswith(".webp") else ("image/png" if fname.endswith(".png") else "image/jpeg")
                    self._send(200, ct, open(fpath, "rb").read())
                    return
            self._send(404, "text/plain; charset=utf-8", "مسیر پیدا نشد.".encode("utf-8"))

        def do_POST(self):
            path = unquote(self.path.split("?", 1)[0])
            if path not in upload_map:
                self._send(404, "application/json; charset=utf-8", '{"ok":false,"message":"مسیر آپلود نامعتبر"}'.encode("utf-8"))
                return
            rule = upload_map[path]
            clen = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(clen)
            raw_fn, fdata = _parse_multipart(self.headers.get("Content-Type", ""), body)
            if not raw_fn or fdata is None:
                self._send(400, "application/json; charset=utf-8", '{"ok":false,"message":"فایل دریافت نشد."}'.encode("utf-8"))
                return

            base, ext = _safe_split_filename(raw_fn)
            in_name = f"{base}.{ext}"
            in_path = os.path.join("uploads", in_name)
            with open(in_path, "wb") as f:
                f.write(fdata)

            final_name, final_path = in_name, in_path
            converted = False
            if rule.convert_to_webp and (not rule.only_if_not_webp or ext != "webp"):
                out_name = f"{base}.webp"
                out_path = os.path.join("uploads", out_name)
                res = subprocess.run(
                    ["cwebp", "-quiet", "-q", str(rule.quality), in_path, "-o", out_path],
                    capture_output=True,
                )
                if res.returncode == 0 and os.path.isfile(out_path):
                    converted = True
                    final_name, final_path = out_name, out_path
                    if rule.replace_original and in_path != out_path and os.path.isfile(in_path):
                        os.remove(in_path)

            payload = {
                "ok": True,
                "converted": converted,
                "message": rule.response_text,
                "file": final_name,
                "original_bytes": len(fdata),
                "final_bytes": os.path.getsize(final_path),
                "url": f"/uploads/{final_name}",
            }
            self._send(200, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    print(f"سرور زنده هادی (Dev Server) روی http://localhost:{port} روشن شد.")
    print("مرورگر گوشی را باز کن و عکس انتخاب کن تا خودکار به WebP تبدیل شود.")
    print("برای توقف: Ctrl + C")
    httpd = _ReusableServer(("0.0.0.0", port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nسرور زنده هادی با موفقیت متوقف شد.")
    finally:
        httpd.server_close()

def build_shared_host(prog: HadiProgram, out_dir: str = "dist/shared_host"):
    if prog.server is None:
        raise RuntimeError("هیچ «بخش سرور:» در این فایل تعریف نشده است!")
    os.makedirs(out_dir, exist_ok=True)
    srv = prog.server

    routes_php_items = []
    for r in srv.routes:
        p = r.path.replace("\\", "\\\\").replace("'", "\\'")
        b = r.response_text.replace("\\", "\\\\").replace("'", "\\'")
        j = "true" if r.is_json else "false"
        routes_php_items.append(f"    '{p}' => ['body' => '{b}', 'json' => {j}],")
    routes_php = "\n".join(routes_php_items)

    u = srv.upload_rules[0] if srv.upload_rules else None
    up_path = (u.path if u else "/آپلود").replace("'", "\\'")
    up_enabled = "true" if u else "false"
    up_conv = "true" if (u and u.convert_to_webp) else "false"
    up_q = u.quality if u else 85
    up_rep = "true" if (u and u.replace_original) else "false"
    up_only = "true" if (u and u.only_if_not_webp) else "false"
    up_msg = (u.response_text if u else "تصویر ذخیره شد.").replace("'", "\\'")

    php_code = f"""<?php
// خروجی خودکار زبان برنامه‌نویسی هادی — مخصوص هاست اشتراکی (cPanel / DirectAdmin)
declare(strict_types=1);

$routes = [
{routes_php}
];

$uploadCfg = [
    'enabled' => {up_enabled},
    'path' => '{up_path}',
    'convert_webp' => {up_conv},
    'quality' => {up_q},
    'replace_original' => {up_rep},
    'only_if_not_webp' => {up_only},
    'message' => '{up_msg}',
];

$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
$uri = rawurldecode(parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?: '/');
$uploadDir = __DIR__ . '/uploads';
if (!is_dir($uploadDir)) {{ @mkdir($uploadDir, 0755, true); }}

if ($method === 'POST' && $uploadCfg['enabled'] && ($uri === $uploadCfg['path'] || isset($_FILES['file']))) {{
    header('Content-Type: application/json; charset=utf-8');
    if (empty($_FILES['file']) || $_FILES['file']['error'] !== UPLOAD_ERR_OK) {{
        http_response_code(400);
        echo json_encode(['ok' => false, 'message' => 'فایل تصویری دریافت نشد.'], JSON_UNESCAPED_UNICODE);
        exit;
    }}
    $origName = basename($_FILES['file']['name']);
    $ext = strtolower(pathinfo($origName, PATHINFO_EXTENSION) ?: 'bin');
    $base = preg_replace('/[^a-zA-Z0-9_\\-]/', '', pathinfo($origName, PATHINFO_FILENAME)) ?: ('img_' . time());
    $inName = $base . '.' . $ext;
    $inPath = $uploadDir . '/' . $inName;
    move_uploaded_file($_FILES['file']['tmp_name'], $inPath);
    $origBytes = filesize($inPath);

    $finalName = $inName;
    $finalPath = $inPath;
    $converted = false;

    if ($uploadCfg['convert_webp'] && (!$uploadCfg['only_if_not_webp'] || $ext !== 'webp')) {{
        $outName = $base . '.webp';
        $outPath = $uploadDir . '/' . $outName;
        if (class_exists('Imagick')) {{
            $im = new Imagick($inPath);
            $im->setImageFormat('webp');
            $im->setImageCompressionQuality($uploadCfg['quality']);
            $im->writeImage($outPath);
            $im->clear();
            $converted = true;
        }} elseif (function_exists('imagecreatefromstring') && function_exists('imagewebp')) {{
            $img = @imagecreatefromstring(file_get_contents($inPath));
            if ($img !== false) {{
                imagepalettetotruecolor($img);
                imagealphablending($img, true);
                imagesavealpha($img, true);
                $converted = imagewebp($img, $outPath, $uploadCfg['quality']);
                imagedestroy($img);
            }}
        }}
        if ($converted && file_exists($outPath)) {{
            $finalName = $outName;
            $finalPath = $outPath;
            if ($uploadCfg['replace_original'] && $inPath !== $outPath) {{ @unlink($inPath); }}
        }}
    }}

    echo json_encode([
        'ok' => true,
        'converted' => $converted,
        'message' => $uploadCfg['message'],
        'file' => $finalName,
        'original_bytes' => $origBytes,
        'final_bytes' => filesize($finalPath),
        'url' => 'uploads/' . $finalName,
    ], JSON_UNESCAPED_UNICODE);
    exit;
}}

if (isset($routes[$uri])) {{
    $r = $routes[$uri];
    header('Content-Type: ' . ($r['json'] ? 'application/json' : 'text/plain') . '; charset=utf-8');
    echo $r['body'];
    exit;
}}
?><!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>سرور زبان هادی (هاست اشتراکی)</title>
<style>body{{font-family:Tahoma,sans-serif;background:#f1f5f9;padding:24px;display:flex;justify-content:center}}.card{{background:#fff;max-width:520px;width:100%;padding:24px;border-radius:16px;box-shadow:0 10px 30px rgba(0,0,0,.08)}}button{{width:100%;padding:12px;background:#16a34a;color:#fff;border:none;border-radius:10px;margin-top:10px;font-family:inherit;cursor:pointer}}</style>
</head><body><div class="card">
  <h1>سرور زبان برنامه‌نویسی هادی</h1>
  <p>نسخه آماده استقرار روی هاست اشتراکی (cPanel / DirectAdmin)</p>
  <input type="file" id="f" accept="image/*"><button onclick="up()">آپلود و تبدیل به WebP</button>
  <pre id="out"></pre>
  <script>async function up(){{const f=document.getElementById('f').files[0];if(!f)return;const fd=new FormData();fd.append('file',f);const r=await fetch(location.href,{{method:'POST',body:fd}});document.getElementById('out').textContent=JSON.stringify(await r.json(),null,2);}}</script>
</div></body></html>
"""
    out_file = os.path.join(out_dir, "index.php")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(php_code)
    return out_file
