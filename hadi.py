import sys, os, re, html, shutil
from urllib.parse import quote

COLORS = {
    "سفید": "#ffffff",
    "سیاه": "#111111",
    "مشکی": "#111111",
    "آبی": "#2563eb",
    "قرمز": "#dc2626",
    "سبز": "#16a34a",
    "زرد": "#eab308",
    "خاکستری": "#e5e7eb",
    "طوسی": "#e5e7eb",
    "نارنجی": "#f97316",
    "بنفش": "#7c3aed",
    "صورتی": "#ec4899",
}

def norm(text):
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك\u200c", "01234567890123456789یک ")
    return re.sub(r"\s+", " ", text.translate(table)).strip()

def parse_dims(line, default_w, default_h):
    m = re.search(r"ابعاد\s*(\d+)\s*در\s*(\d+)", line)
    if m:
        return int(m.group(1)), int(m.group(2))
    return default_w, default_h

def parse_color(line, default="#ffffff"):
    for fa, code in COLORS.items():
        if re.search(rf"(?:بک\s*گراند|پس\s*زمینه|رنگ)\s*{fa}", line):
            return code
    m = re.search(r"(#[0-9a-fA-F]{3,6})", line)
    if m:
        return m.group(1)
    return default

def parse_side(line, default="right"):
    if "سمت راست" in line:
        return "right"
    if "سمت چپ" in line:
        return "left"
    if "وسط" in line:
        return "center"
    return default

def read_text_payload(raw_line, lines, idx):
    if ":" in raw_line:
        after = raw_line.split(":", 1)[1].strip()
        if after:
            return after, idx
    j = idx + 1
    while j < len(lines):
        cand = lines[j].strip()
        if cand and not cand.startswith("#"):
            return cand, j
        j += 1
    return "", idx

def make_placeholder_svg(label, w, h):
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<rect width="{w}" height="{h}" fill="#f1f5f9" rx="16"/>'
        f'<rect x="16" y="16" width="{max(w-32,10)}" height="{max(h-32,10)}" fill="none" stroke="#94a3b8" stroke-width="4" stroke-dasharray="12 8" rx="12"/>'
        f'<text x="50%" y="46%" font-family="sans-serif" font-size="26" fill="#334155" text-anchor="middle">{html.escape(label)}</text>'
        f'<text x="50%" y="56%" font-family="sans-serif" font-size="18" fill="#64748b" text-anchor="middle">{w} × {h}</text>'
        f'</svg>'
    )
    return "data:image/svg+xml;charset=utf-8," + quote(svg)

def compile_hadi(src_path, out_dir="dist"):
    os.makedirs(out_dir, exist_ok=True)
    base_dir = os.path.dirname(os.path.abspath(src_path))
    raw_lines = open(src_path, encoding="utf-8").read().splitlines()

    page_title = "سایت زبان هادی"
    sections = []
    current_section = None
    heading_side = "left"
    last_side = "right"

    def ensure_section():
        nonlocal current_section
        if current_section is None:
            current_section = {"w": 800, "h": 400, "bg": "#ffffff", "right": [], "center": [], "left": []}
            sections.append(current_section)

    i = 0
    while i < len(raw_lines):
        raw = raw_lines[i].strip()
        n = norm(raw)
        if not n or n.startswith("#") or n.startswith("بخش وب"):
            i += 1
            continue

        if "عنوان اصلی" in n:
            page_title, i = read_text_payload(raw, raw_lines, i)

        elif "بخش" in n and any(k in n for k in ("بساز", "ابعاد", "بک گراند", "پس زمینه")):
            w, h = parse_dims(n, 800, 600)
            bg = parse_color(n, "#ffffff")
            current_section = {"w": w, "h": h, "bg": bg, "right": [], "center": [], "left": []}
            sections.append(current_section)

        elif "تصویر" in n:
            ensure_section()
            m = re.search(r"تصویر\s+([./\w\-]+\.\w+)", raw)
            if m:
                img_src = m.group(1)
            else:
                m2 = re.search(r"تصویر\s+([^\s]+)", raw)
                img_src = m2.group(1).removesuffix("را") if m2 else ""
            iw, ih = parse_dims(n, 300, 300)
            side = parse_side(n, "right")
            last_side = side
            local_img = os.path.normpath(os.path.join(base_dir, img_src))
            if os.path.isfile(local_img):
                shutil.copy2(local_img, os.path.join(out_dir, os.path.basename(local_img)))
            current_section[side].append({"type": "img", "src": img_src, "w": iw, "h": ih})

        elif "پاراگراف" in n or "متن" in n:
            ensure_section()
            text, i = read_text_payload(raw, raw_lines, i)
            side = heading_side if "تیتر" in n else parse_side(n, last_side)
            last_side = side
            current_section[side].append({"type": "p", "text": text})

        elif "تیتر" in n or "عنوان" in n:
            ensure_section()
            text, i = read_text_payload(raw, raw_lines, i)
            side = parse_side(n, "right")
            heading_side = side
            last_side = side
            current_section[side].append({"type": "h2", "text": text})

        else:
            print(f"هشدار در خط {i+1}: «{raw}» شناسایی نشد و رد شد.")

        i += 1

    def render_item(item):
        if item["type"] == "img":
            src = html.escape(item["src"])
            fallback = make_placeholder_svg(item["src"], item["w"], item["h"])
            return (
                f'<img class="hadi-img" src="{src}" width="{item["w"]}" height="{item["h"]}" '
                f'style="width:{item["w"]}px;max-width:100%;height:auto;aspect-ratio:{item["w"]}/{item["h"]};" '
                f'alt="تصویر" onerror="this.onerror=null;this.src=\'{fallback}\';">'
            )
        if item["type"] == "h2":
            return f'<h2 class="hadi-title">{html.escape(item["text"])}</h2>'
        if item["type"] == "p":
            return f'<p class="hadi-text">{html.escape(item["text"])}</p>'
        return ""

    sections_html = []
    for sec in sections:
        cols = []
        for col_name in ("right", "center", "left"):
            if sec[col_name]:
                inner = "\n      ".join(render_item(x) for x in sec[col_name])
                cols.append(f'    <div class="hadi-col hadi-{col_name}">\n      {inner}\n    </div>')
        sec_html = (
            f'  <section class="hadi-section" style="width:{sec["w"]}px;min-height:{sec["h"]}px;background:{sec["bg"]};">\n'
            + "\n".join(cols)
            + "\n  </section>"
        )
        sections_html.append(sec_html)

    full_html = f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px 16px;
      font-family: Tahoma, system-ui, sans-serif;
      background: #f1f5f9;
      color: #0f172a;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 20px;
    }}
    .page-header {{
      margin: 0;
      font-size: 1.8rem;
      color: #1e293b;
    }}
    .hadi-section {{
      max-width: 100%;
      padding: 24px;
      border-radius: 16px;
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.08);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 24px;
    }}
    .hadi-col {{
      flex: 1 1 220px;
    }}
    .hadi-center {{
      text-align: center;
    }}
    .hadi-img {{
      display: block;
      object-fit: contain;
      border-radius: 12px;
      background: #ffffff;
    }}
    .hadi-title {{
      margin: 0 0 12px 0;
      font-size: 1.5rem;
      color: #0f172a;
    }}
    .hadi-text {{
      margin: 0;
      line-height: 1.8;
      font-size: 1.05rem;
      color: #475569;
    }}
    .hadi-badge {{
      font-size: 0.85rem;
      color: #64748b;
    }}
  </style>
</head>
<body>
  <h1 class="page-header">{html.escape(page_title)}</h1>
{chr(10).join(sections_html)}
  <footer class="hadi-badge">ساخته شده با کامپایلر زبان برنامه‌نویسی هادی (نسخه ۰.۲)</footer>
</body>
</html>
"""
    out_file = os.path.join(out_dir, "index.html")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(full_html)
    print(f"کامپایل با موفقیت انجام شد -> {out_file}")

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "home.hadi"
    compile_hadi(src)
