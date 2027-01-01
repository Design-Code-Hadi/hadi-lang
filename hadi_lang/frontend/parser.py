import re
from hadi_lang.frontend.normalizer import normalize_line, clean_var_name
from hadi_lang.ir.nodes import (
    HadiProgram, Assign, PrintNum, Num, Var, BinOp, WebSection, WebItem
)

COLORS = {
    "سفید": "#ffffff", "سیاه": "#111111", "مشکی": "#111111",
    "آبی": "#2563eb", "قرمز": "#dc2626", "سبز": "#16a34a",
    "زرد": "#eab308", "خاکستری": "#e5e7eb", "طوسی": "#e5e7eb",
    "نارنجی": "#f97316", "بنفش": "#7c3aed", "صورتی": "#ec4899",
}

class HadiSyntaxError(Exception):
    def __init__(self, file_path: str, line: int, cause: str, hint: str = ""):
        msg = f"[خطا در فایل {file_path} - خط {line}]\nعلت: {cause}"
        if hint:
            msg += f"\nپیشنهاد: {hint}"
        super().__init__(msg)

def _parse_dims(line: str, dw: int, dh: int):
    m = re.search(r"ابعاد\s*(\d+)\s*در\s*(\d+)", line)
    return (int(m.group(1)), int(m.group(2))) if m else (dw, dh)

def _parse_color(line: str, default: str = "#ffffff", any_word: bool = False):
    for fa, code in COLORS.items():
        if any_word and fa in line:
            return code
        if re.search(rf"(?:بک\s*گراند|پس\s*زمینه|رنگ)\s*{fa}", line):
            return code
    m = re.search(r"(#[0-9a-fA-F]{3,6})", line)
    return m.group(1) if m else default

def _parse_side(line: str, default: str = "right"):
    if "سمت راست" in line:
        return "right"
    if "سمت چپ" in line:
        return "left"
    if "وسط" in line:
        return "center"
    return default

def _read_payload(raw_line: str, lines, idx: int):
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

def _parse_atom(token: str, last_subject, file_path: str, line_no: int):
    t = normalize_line(token).rstrip(".،")
    if t in ("آن", "اون"):
        if not last_subject:
            raise HadiSyntaxError(
                file_path, line_no,
                "ضمیر «آن» به هیچ مقدار قبلی اشاره نمی‌کند.",
                "قبل از استفاده از «آن را»، ابتدا یک متغیر یا مقدار تعریف کنید."
            )
        return Var(last_subject)
    if t.isdigit():
        return Num(int(t))
    return Var(clean_var_name(t))

def _parse_expr(expr: str, last_subject, file_path: str, line_no: int):
    s = normalize_line(expr).rstrip(".،")
    ops = [
        ("به اضافه", "+"), ("منهای", "-"), ("ضربدر", "*"), ("تقسیم بر", "/"),
        ("+", "+"), ("-", "-"), ("*", "*"), ("/", "/"),
    ]
    for word, sym in ops:
        if word in s:
            left, right = s.split(word, 1)
            if left.strip() and right.strip():
                return BinOp(
                    sym,
                    _parse_atom(left, last_subject, file_path, line_no),
                    _parse_atom(right, last_subject, file_path, line_no),
                )
    return _parse_atom(s, last_subject, file_path, line_no)

def parse_file(file_path: str) -> HadiProgram:
    raw_lines = open(file_path, encoding="utf-8").read().splitlines()
    prog = HadiProgram()
    mode = "logic"
    current_sec = None
    heading_side = "left"
    last_side = "right"
    last_subject = None

    def ensure_sec():
        nonlocal current_sec
        if current_sec is None:
            current_sec = WebSection()
            prog.web_sections.append(current_sec)

    i = 0
    while i < len(raw_lines):
        raw = raw_lines[i].strip()
        n = normalize_line(raw)
        line_no = i + 1

        if not n or n.startswith("#"):
            i += 1
            continue

        if n.startswith("بخش وب"):
            mode = "web"
            i += 1
            continue
        if n.startswith("بخش مشترک") or n.startswith("بخش منطق"):
            mode = "logic"
            i += 1
            continue

        if mode == "web":
            if "عنوان اصلی" in n:
                prog.page_title, i = _read_payload(raw, raw_lines, i)
            elif "بخش" in n and any(k in n for k in ("بساز", "ابعاد", "بک گراند", "پس زمینه")):
                w, h = _parse_dims(n, 800, 600)
                bg = _parse_color(n, "#ffffff")
                current_sec = WebSection(w=w, h=h, bg=bg)
                prog.web_sections.append(current_sec)
            elif "تصویر" in n:
                ensure_sec()
                m = re.search(r"تصویر\s+([./\w\-]+\.\w+)", raw)
                src = m.group(1) if m else ""
                iw, ih = _parse_dims(n, 300, 300)
                side = _parse_side(n, "right")
                last_side = side
                getattr(current_sec, side).append(WebItem(kind="img", src=src, w=iw, h=ih))
            elif "دکمه" in n:
                ensure_sec()
                m = re.search(r'[«"]([^»"]+)[»"]', raw)
                label = m.group(1) if m else "دکمه"
                color = _parse_color(n, "#16a34a", any_word=True)
                side = heading_side if ("تیتر" in n or "پاراگراف" in n) else _parse_side(n, last_side)
                last_side = side
                getattr(current_sec, side).append(WebItem(kind="button", text=label, color=color))
            elif "پاراگراف" in n or "متن" in n:
                ensure_sec()
                text, i = _read_payload(raw, raw_lines, i)
                side = heading_side if "تیتر" in n else _parse_side(n, last_side)
                last_side = side
                getattr(current_sec, side).append(WebItem(kind="p", text=text))
            elif "تیتر" in n or "عنوان" in n:
                ensure_sec()
                text, i = _read_payload(raw, raw_lines, i)
                side = _parse_side(n, "right")
                heading_side = side
                last_side = side
                getattr(current_sec, side).append(WebItem(kind="h2", text=text))
            else:
                raise HadiSyntaxError(file_path, line_no, f"دستور وب «{raw}» شناخته نشد.")
        else:
            clean = n.rstrip(".،")
            m_print1 = re.match(r"^(.+?)\s+را\s+(?:بنویس|چاپ کن|نشان بده)$", clean)
            m_print2 = re.match(r"^(?:چاپ|بنویس)\s*\((.+)\)$", clean)
            m_ass1 = re.match(r"^(.+?)\s+را\s+(.+?)\s+(?:در نظر بگیر|بگذار|قرار بده)$", clean)
            m_ass2 = re.match(r"^(.+?)\s+برابر\s+است\s+با\s+(.+)$", clean)
            m_ass3 = re.match(r"^(.+?)\s+برابر\s+(.+?)\s+(?:باشد|است)$", clean)
            m_ass4 = re.match(r"^(.+?)\s*=\s*(.+)$", clean)

            if m_print1 or m_print2:
                raw_expr = (m_print1 or m_print2).group(1)
                expr = _parse_expr(raw_expr, last_subject, file_path, line_no)
                prog.logic.append(PrintNum(expr=expr, line=line_no))
            elif m_ass1 or m_ass2 or m_ass3 or m_ass4:
                m = m_ass1 or m_ass2 or m_ass3 or m_ass4
                name = clean_var_name(m.group(1))
                expr = _parse_expr(m.group(2), last_subject, file_path, line_no)
                prog.logic.append(Assign(name=name, expr=expr, line=line_no))
                last_subject = name
            else:
                raise HadiSyntaxError(
                    file_path, line_no,
                    f"دستور «{raw}» قابل فهم نیست.",
                    "مثال مجاز: «قیمت را ۲۵۰ در نظر بگیر.» یا «آن را بنویس.»"
                )
        i += 1
    return prog
