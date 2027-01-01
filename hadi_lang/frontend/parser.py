import re
from hadi_lang.frontend.normalizer import normalize_line, clean_var_name
from hadi_lang.ir.nodes import (
    HadiProgram, FuncDef, Assign, PrintExpr, PrintStr, ReturnStmt,
    IfStmt, RepeatStmt, WhileStmt, Num, Var, BinOp, Call,
    WebSection, WebItem, WebState, WebEvent,
    ServerSpec, ServerRoute, UploadRule
)

COLORS = {
    "سفید": "#ffffff", "سیاه": "#111111", "مشکی": "#111111",
    "آبی": "#2563eb", "قرمز": "#dc2626", "سبز": "#16a34a",
    "زرد": "#eab308", "خاکستری": "#e5e7eb", "طوسی": "#e5e7eb",
    "نارنجی": "#f97316", "بنفش": "#7c3aed", "صورتی": "#ec4899",
}

OP_WORDS = [
    ("بیشتر یا مساوی", ">="), ("بزرگتر یا مساوی", ">="),
    ("کمتر یا مساوی", "<="), ("کوچکتر یا مساوی", "<="),
    ("بیشتر از", ">"), ("بزرگتر از", ">"),
    ("کمتر از", "<"), ("کوچکتر از", "<"),
    ("برابر نباشد با", "!="), ("مخالف با", "!="), ("غیر از", "!="), ("مخالف", "!="),
    ("برابر با", "=="), ("مساوی با", "=="), ("برابر", "=="), ("مساوی", "=="),
    ("به اضافه", "+"), ("بعلاوه", "+"),
    ("منهای", "-"),
    ("ضرب در", "*"), ("ضربدر", "*"),
    ("تقسیم بر", "/"),
    ("باقیمانده بر", "%"), ("باقیمانده", "%"),
]

SYM_RE = re.compile(r"==|!=|>=|<=|[(),،+\-*/%<>]")

class HadiSyntaxError(Exception):
    def __init__(self, file_path: str, line: int, cause: str, hint: str = ""):
        msg = f"[خطا در فایل {file_path} - خط {line}]\nعلت: {cause}"
        if hint:
            msg += f"\nپیشنهاد: {hint}"
        super().__init__(msg)

def _tokenize_expr(expr_str: str):
    s = normalize_line(expr_str).rstrip(".،")
    for word, sym in OP_WORDS:
        s = re.sub(rf"(?<!\S){re.escape(word)}(?!\S)", f" {sym} ", s)
    tokens = []
    pos = 0
    for m in SYM_RE.finditer(s):
        chunk = s[pos:m.start()].strip()
        if chunk:
            tokens.append(("NUM", int(chunk)) if chunk.isdigit() else ("IDENT", chunk))
        sym = "," if m.group(0) == "،" else m.group(0)
        tokens.append(("SYM", sym))
        pos = m.end()
    tail = s[pos:].strip()
    if tail:
        tokens.append(("NUM", int(tail)) if tail.isdigit() else ("IDENT", tail))
    return tokens

class _ExprParser:
    def __init__(self, tokens, last_subject, file_path, line_no):
        self.tokens = tokens
        self.pos = 0
        self.last_subject = last_subject
        self.file_path = file_path
        self.line_no = line_no

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def eat(self):
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self):
        if not self.tokens:
            raise HadiSyntaxError(self.file_path, self.line_no, "عبارت خالی است.")
        node = self.parse_cmp()
        if self.pos < len(self.tokens):
            raise HadiSyntaxError(self.file_path, self.line_no, f"نشانه اضافی «{self.tokens[self.pos][1]}» در عبارت.")
        return node

    def parse_cmp(self):
        left = self.parse_add()
        while self.peek() and self.peek()[0] == "SYM" and self.peek()[1] in ("==", "!=", ">", "<", ">=", "<="):
            op = self.eat()[1]
            right = self.parse_add()
            left = BinOp(op, left, right)
        return left

    def parse_add(self):
        left = self.parse_mul()
        while self.peek() and self.peek()[0] == "SYM" and self.peek()[1] in ("+", "-"):
            op = self.eat()[1]
            right = self.parse_mul()
            left = BinOp(op, left, right)
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while self.peek() and self.peek()[0] == "SYM" and self.peek()[1] in ("*", "/", "%"):
            op = self.eat()[1]
            right = self.parse_unary()
            left = BinOp(op, left, right)
        return left

    def parse_unary(self):
        if self.peek() == ("SYM", "-"):
            self.eat()
            return BinOp("-", Num(0), self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        tok = self.peek()
        if not tok:
            raise HadiSyntaxError(self.file_path, self.line_no, "عبارت ناقص است.")
        if tok[0] == "NUM":
            self.eat()
            return Num(tok[1])
        if tok == ("SYM", "("):
            self.eat()
            expr = self.parse_cmp()
            if self.peek() != ("SYM", ")"):
                raise HadiSyntaxError(self.file_path, self.line_no, "پرانتز بسته «)» فراموش شده است.")
            self.eat()
            return expr
        if tok[0] == "IDENT":
            raw_name = self.eat()[1]
            if self.peek() == ("SYM", "("):
                self.eat()
                args = []
                if self.peek() != ("SYM", ")"):
                    args.append(self.parse_cmp())
                    while self.peek() == ("SYM", ","):
                        self.eat()
                        args.append(self.parse_cmp())
                if self.peek() != ("SYM", ")"):
                    raise HadiSyntaxError(self.file_path, self.line_no, "پرانتز بسته فراخوانی کار فراموش شده است.")
                self.eat()
                return Call(clean_var_name(raw_name), args, self.line_no)
            if raw_name in ("آن", "اون"):
                if not self.last_subject:
                    raise HadiSyntaxError(
                        self.file_path, self.line_no,
                        "ضمیر «آن» به هیچ مقدار قبلی اشاره نمی‌کند.",
                        "ابتدا یک متغیر تعریف کنید و سپس از «آن را» استفاده کنید."
                    )
                return Var(self.last_subject)
            return Var(clean_var_name(raw_name))
        raise HadiSyntaxError(self.file_path, self.line_no, f"عبارت «{tok[1]}» نامعتبر است.")

def _parse_expr(text, last_subject, file_path, line_no):
    return _ExprParser(_tokenize_expr(text), last_subject, file_path, line_no).parse()

def _parse_dims(line: str, dw: int, dh: int):
    m = re.search(r"ابعاد\s*(\d+)\s*در\s*(\d+)", line)
    if m:
        return int(m.group(1)), int(m.group(2))
    mw = re.search(r"عرض\s*(\d+)", line)
    if mw:
        return int(mw.group(1)), 0
    return dw, dh

def _parse_color(line: str, default: str = "#ffffff", any_word: bool = False):
    for fa, code in COLORS.items():
        if any_word and fa in line:
            return code
        if re.search(rf"(?:بک\s*گراند|پس\s*زمینه|رنگ)\s*{fa}", line):
            return code
    m = re.search(r"(#[0-9a-fA-F]{3,6})", line)
    return m.group(1) if m else default

def _parse_side(line: str, default: str = "right"):
    if "سمت راست" in line: return "right"
    if "سمت چپ" in line: return "left"
    if "وسط" in line: return "center"
    return default

def _read_web_payload(raw_line, lines, idx):
    if ":" in raw_line:
        after = raw_line.split(":", 1)[1].strip()
        if after:
            return after, idx
    j = idx + 1
    while j < len(lines):
        cand = lines[j][2]
        if cand and not cand.startswith("#"):
            return cand, j
        j += 1
    return "", idx

def _parse_logic_block(items, idx, min_indent, state, prog, file_path, allow_func=False):
    stmts = []
    while idx < len(items):
        line_no, indent, raw = items[idx]
        if indent < min_indent:
            break
        n = normalize_line(raw)
        clean = n.rstrip(".،")

        if clean in ("تمام", "پایان"):
            idx += 1
            break

        m_func = re.match(r"^کار\s+(.+?)(?:\s+با\s+ورودی\s+(.+?))?(?:\s+که\s+خروجی.*?)?\s*:$", n)
        if m_func:
            if not allow_func:
                raise HadiSyntaxError(file_path, line_no, "تعریف «کار» باید در سطح اصلی بخش باشد.")
            fname = clean_var_name(m_func.group(1))
            params = []
            if m_func.group(2):
                raw_params = re.split(r"\s+و\s+|[،,]", m_func.group(2))
                for p in raw_params:
                    p_clean = re.sub(r"\([^)]*\)", "", p).strip()
                    if p_clean:
                        params.append(clean_var_name(p_clean))
            idx += 1
            if idx >= len(items) or items[idx][1] <= indent:
                raise HadiSyntaxError(file_path, line_no, f"بدنه کار «{fname}» خالی است.")
            fn_state = {"last": params[0] if params else None}
            body, idx = _parse_logic_block(items, idx, items[idx][1], fn_state, prog, file_path, allow_func=False)
            prog.functions.append(FuncDef(name=fname, params=params, body=body, line=line_no))
            continue

        m_if = re.match(r"^اگر\s+(.+?)(?:\s+(?:بود|است|باشد))?\s*:$", n)
        if m_if:
            cond = _parse_expr(m_if.group(1), state["last"], file_path, line_no)
            idx += 1
            if idx >= len(items) or items[idx][1] <= indent:
                raise HadiSyntaxError(file_path, line_no, "بدنه شرط «اگر» خالی است.")
            then_body, idx = _parse_logic_block(items, idx, items[idx][1], state, prog, file_path)
            root_if = IfStmt(cond=cond, then_body=then_body, else_body=[], line=line_no)
            tail_if = root_if

            while idx < len(items) and items[idx][1] == indent:
                n_next = normalize_line(items[idx][2])
                m_elif = re.match(r"^وگرنه\s+اگر\s+(.+?)(?:\s+(?:بود|است|باشد))?\s*:$", n_next)
                m_else = re.match(r"^وگرنه\s*:$", n_next)
                if m_elif:
                    e_line = items[idx][0]
                    e_cond = _parse_expr(m_elif.group(1), state["last"], file_path, e_line)
                    idx += 1
                    if idx >= len(items) or items[idx][1] <= indent:
                        raise HadiSyntaxError(file_path, e_line, "بدنه «وگرنه اگر» خالی است.")
                    e_then, idx = _parse_logic_block(items, idx, items[idx][1], state, prog, file_path)
                    nested = IfStmt(cond=e_cond, then_body=e_then, else_body=[], line=e_line)
                    tail_if.else_body = [nested]
                    tail_if = nested
                elif m_else:
                    e_line = items[idx][0]
                    idx += 1
                    if idx >= len(items) or items[idx][1] <= indent:
                        raise HadiSyntaxError(file_path, e_line, "بدنه «وگرنه» خالی است.")
                    tail_if.else_body, idx = _parse_logic_block(items, idx, items[idx][1], state, prog, file_path)
                    break
                else:
                    break
            stmts.append(root_if)
            continue

        m_rep = re.match(r"^تکرار\s+(.+?)\s+بار\s*:$", n)
        if m_rep:
            cnt = _parse_expr(m_rep.group(1), state["last"], file_path, line_no)
            idx += 1
            if idx >= len(items) or items[idx][1] <= indent:
                raise HadiSyntaxError(file_path, line_no, "بدنه حلقه «تکرار» خالی است.")
            body, idx = _parse_logic_block(items, idx, items[idx][1], state, prog, file_path)
            stmts.append(RepeatStmt(count=cnt, body=body, line=line_no))
            continue

        m_whl = re.match(r"^تا\s+وقتی\s+(.+?)(?:\s+(?:است|بود|باشد))?\s*:$", n)
        if m_whl:
            cond = _parse_expr(m_whl.group(1), state["last"], file_path, line_no)
            idx += 1
            if idx >= len(items) or items[idx][1] <= indent:
                raise HadiSyntaxError(file_path, line_no, "بدنه حلقه «تا وقتی» خالی است.")
            body, idx = _parse_logic_block(items, idx, items[idx][1], state, prog, file_path)
            stmts.append(WhileStmt(cond=cond, body=body, line=line_no))
            continue

        raw_clean = raw.rstrip(".،").strip()
        m_pstr1 = re.match(r'^(?:بنویس|چاپ\s*کن|چاپ|نشان\s*بده|پیام)\s*[«"]([^»"]+)[»"]$', raw_clean)
        m_pstr2 = re.match(r'^(?:متن\s+|پیام\s+)?[«"]([^»"]+)[»"]\s+را\s+(?:بنویس|چاپ\s*کن|نشان\s*بده)$', raw_clean)
        m_pstr3 = re.match(r'^(?:بنویس|چاپ|پیام)\s*\(\s*[«"]([^»"]+)[»"]\s*\)$', raw_clean)
        if m_pstr1 or m_pstr2 or m_pstr3:
            text = (m_pstr1 or m_pstr2 or m_pstr3).group(1)
            stmts.append(PrintStr(text=text, line=line_no))
            idx += 1
            continue

        m_ret1 = re.match(r"^(.+?)\s+را\s+برگردان$", clean)
        m_ret2 = re.match(r"^برگردان\s+(.+)$", clean)
        if m_ret1 or m_ret2:
            expr = _parse_expr((m_ret1 or m_ret2).group(1), state["last"], file_path, line_no)
            stmts.append(ReturnStmt(expr=expr, line=line_no))
            idx += 1
            continue

        m_delta = re.match(r"^(.+?)\s+را\s+(.+?)\s*(?:واحد|تا)?\s+(زیاد|اضافه|کم)\s+کن$", clean)
        if m_delta:
            vname = state["last"] if m_delta.group(1).strip() in ("آن", "اون") else clean_var_name(m_delta.group(1))
            if not vname:
                raise HadiSyntaxError(file_path, line_no, "متغیری برای تغییر مشخص نیست.")
            amt = _parse_expr(m_delta.group(2), state["last"], file_path, line_no)
            op = "-" if m_delta.group(3) == "کم" else "+"
            stmts.append(Assign(name=vname, expr=BinOp(op, Var(vname), amt), line=line_no))
            state["last"] = vname
            idx += 1
            continue

        m_print1 = re.match(r"^(.+?)\s+را\s+(?:بنویس|چاپ کن|نشان بده)$", clean)
        m_print2 = re.match(r"^(?:چاپ|بنویس)\s*\((.+)\)$", clean)
        if m_print1 or m_print2:
            expr = _parse_expr((m_print1 or m_print2).group(1), state["last"], file_path, line_no)
            stmts.append(PrintExpr(expr=expr, line=line_no))
            idx += 1
            continue

        m_ass1 = re.match(r"^(.+?)\s+را\s+(.+?)\s+(?:در نظر بگیر|بگذار|قرار بده)$", clean)
        m_ass2 = re.match(r"^(.+?)\s+برابر\s+است\s+با\s+(.+)$", clean)
        m_ass3 = re.match(r"^(.+?)\s+برابر\s+(.+?)\s+(?:باشد|است)$", clean)
        m_ass4 = re.match(r"^(.+?)\s*=\s*(.+)$", clean)
        if m_ass1 or m_ass2 or m_ass3 or m_ass4:
            m = m_ass1 or m_ass2 or m_ass3 or m_ass4
            name = clean_var_name(m.group(1))
            expr = _parse_expr(m.group(2), state["last"], file_path, line_no)
            stmts.append(Assign(name=name, expr=expr, line=line_no))
            state["last"] = name
            idx += 1
            continue

        raise HadiSyntaxError(
            file_path, line_no,
            f"دستور «{raw}» قابل فهم نیست.",
            "مثال: «قیمت را ۲۵۰ در نظر بگیر.» یا «اگر جمع بیشتر از ۵۰۰ بود:» یا «بنویس «سلام».»"
        )
    return stmts, idx

def _parse_web_lines(web_lines, prog: HadiProgram, file_path: str):
    current_sec = None
    sec_indent = -1
    last_sec_w = 600
    heading_side = "left"
    last_side = "right"
    logic_state = {"last": None}

    def close_sec_if_dedented(cur_indent):
        nonlocal current_sec, sec_indent
        if current_sec is not None and sec_indent >= 0 and cur_indent <= sec_indent:
            current_sec = None
            sec_indent = -1

    def ensure_sec(cur_indent):
        nonlocal current_sec, sec_indent
        close_sec_if_dedented(cur_indent)
        if current_sec is None:
            current_sec = WebSection(w=last_sec_w, h=0, bg="#ffffff", kind="section")
            prog.web_sections.append(current_sec)
            sec_indent = -1

    i = 0
    while i < len(web_lines):
        line_no, indent, raw = web_lines[i]
        n = normalize_line(raw)

        if n.startswith("حالت "):
            rest = n[len("حالت "):].rstrip(".،").strip()
            m1 = re.match(r"^(.+?)\s+را\s+(.+?)\s+(?:در نظر بگیر|بگذار|قرار بده)$", rest)
            m2 = re.match(r"^(.+?)\s+برابر\s+است\s+با\s+(.+)$", rest)
            m3 = re.match(r"^(.+?)\s+برابر\s+(.+?)\s+(?:باشد|است)$", rest)
            m4 = re.match(r"^(.+?)\s*=\s*(.+)$", rest)
            m = m1 or m2 or m3 or m4
            if not m:
                raise HadiSyntaxError(
                    file_path, line_no,
                    f"تعریف حالت «{raw}» نامعتبر است.",
                    "مثال: «حالت تعداد_سبد برابر ۰ باشد.»"
                )
            sname = clean_var_name(m.group(1))
            sexpr = _parse_expr(m.group(2), logic_state["last"], file_path, line_no)
            prog.web_states.append(WebState(name=sname, init=sexpr, line=line_no))
            logic_state["last"] = sname
            i += 1
            continue

        m_click = re.match(
            r'^(?:اگر|هر\s*وقت|وقتی)\s+روی\s+(?:این\s+)?دکمه\s*[«"]([^»"]+)[»"]\s+کلیک\s+شد\s*:$',
            n,
        )
        if m_click:
            current_sec = None
            sec_indent = -1
            btn_label = normalize_line(m_click.group(1))
            if i + 1 >= len(web_lines) or web_lines[i + 1][1] <= indent:
                raise HadiSyntaxError(file_path, line_no, f"بدنه رویداد کلیک دکمه «{btn_label}» خالی است.")
            ev_body, next_i = _parse_logic_block(
                web_lines, i + 1, web_lines[i + 1][1], logic_state, prog, file_path, allow_func=False
            )
            prog.web_events.append(WebEvent(button_label=btn_label, body=ev_body, line=line_no))
            i = next_i
            continue

        if "عنوان اصلی" in n:
            prog.page_title, i = _read_web_payload(raw, web_lines, i)
        elif "بخش" in n and any(k in n for k in ("بساز", "ابعاد", "عرض", "بک گراند", "پس زمینه")):
            w, h = _parse_dims(n, 800, 600)
            bg = _parse_color(n, "#ffffff")
            current_sec = WebSection(w=w, h=h, bg=bg, kind="section")
            prog.web_sections.append(current_sec)
            sec_indent = indent
            last_sec_w = w
        elif "خط" in n and any(k in n for k in ("جدا", "افقی", "بساز", "قرار", "بکش")):
            color = _parse_color(n, "#111111", any_word=True)
            m_thick = re.search(r"(?:ضخامت|ارتفاع)\s*(\d+)", n)
            thick = int(m_thick.group(1)) if m_thick else 2
            if "ضخیم" in n:
                thick = 4
            elif "نازک" in n:
                thick = 1
            has_explicit_side = any(k in n for k in ("سمت راست", "سمت چپ", "وسط", "تیتر", "پاراگراف"))
            close_sec_if_dedented(indent)
            if has_explicit_side and current_sec is not None:
                side = heading_side if ("تیتر" in n or "پاراگراف" in n) else _parse_side(n, last_side)
                last_side = side
                getattr(current_sec, side).append(WebItem(kind="divider", h=thick, color=color))
            else:
                prog.web_sections.append(WebSection(w=last_sec_w, h=thick, bg=color, kind="divider"))
                current_sec = None
                sec_indent = -1
        elif "تصویر" in n:
            ensure_sec(indent)
            m = re.search(r"تصویر\s+([./a-zA-Z0-9_\-]+\.[a-zA-Z0-9]+)", raw)
            src = m.group(1) if m else ""
            iw, ih = _parse_dims(n, 300, 300)
            side = _parse_side(n, "right")
            last_side = side
            getattr(current_sec, side).append(WebItem(kind="img", src=src, w=iw, h=ih))
        elif "دکمه" in n:
            ensure_sec(indent)
            m = re.search(r'[«"]([^»"]+)[»"]', raw)
            label = m.group(1) if m else "دکمه"
            n_clean = re.sub(r'[«"][^»"]+[»"]', "", n)
            color = _parse_color(n_clean, "#16a34a", any_word=True)
            side = heading_side if ("تیتر" in n_clean or "پاراگراف" in n_clean) else _parse_side(n_clean, last_side)
            last_side = side
            getattr(current_sec, side).append(WebItem(kind="button", text=label, color=color))
        elif "پاراگراف" in n or "متن" in n:
            ensure_sec(indent)
            text, i = _read_web_payload(raw, web_lines, i)
            side = heading_side if "تیتر" in n else _parse_side(n, last_side)
            last_side = side
            getattr(current_sec, side).append(WebItem(kind="p", text=text))
        elif "تیتر" in n or "عنوان" in n:
            ensure_sec(indent)
            text, i = _read_web_payload(raw, web_lines, i)
            side = _parse_side(n, "right")
            heading_side = side
            last_side = side
            getattr(current_sec, side).append(WebItem(kind="h2", text=text))
        else:
            raise HadiSyntaxError(file_path, line_no, f"دستور وب «{raw}» شناخته نشد.")
        i += 1

def _extract_quoted(raw: str):
    m = re.search(r'[«"]([^»"]+)[»"]', raw)
    return m.group(1) if m else None

def _apply_upload_clause(rule: UploadRule, raw: str, n: str):
    low = n.lower()
    if "غیر از webp" in low or "به غیر از webp" in low or "مخالف webp" in low:
        rule.only_if_not_webp = True
    if "webp" in low and ("تبدیل" in n or "بکن" in n):
        rule.convert_to_webp = True
    mq = re.search(r"کیفیت\s*(\d+)", n)
    if mq:
        rule.quality = max(1, min(100, int(mq.group(1))))
    if "جایگزین" in n:
        rule.replace_original = True
    if "پاسخ" in n or "بفرست" in n:
        txt = _extract_quoted(raw)
        if txt:
            rule.response_text = txt

def _parse_server_lines(srv_lines, prog: HadiProgram, file_path: str):
    if prog.server is None:
        prog.server = ServerSpec()
    srv = prog.server

    i = 0
    while i < len(srv_lines):
        line_no, indent, raw = srv_lines[i]
        n = normalize_line(raw)

        if "پورت" in n:
            mp = re.search(r"پورت\s*(\d+)", n)
            if mp:
                srv.port = int(mp.group(1))
                i += 1
                continue

        # مسیر HTTP
        m_route = re.match(
            r'^(?:وقتی|اگر|هر\s*گاه)\s+کاربری?\s+وارد\s+آدرس\s*[«"]([^»"]+)[»"]\s+شد\s*:$',
            n,
        )
        if m_route:
            rpath = m_route.group(1).strip()
            if not rpath.startswith("/"):
                rpath = "/" + rpath
            resp_text = ""
            is_json = False
            j = i + 1
            while j < len(srv_lines) and srv_lines[j][1] > indent:
                braw = srv_lines[j][2]
                bn = normalize_line(braw)
                if "جیسون" in bn or "json" in bn.lower():
                    is_json = True
                q = _extract_quoted(braw)
                if q is not None:
                    resp_text = q
                j += 1
            srv.routes.append(ServerRoute(path=rpath, response_text=resp_text, is_json=is_json, line=line_no))
            i = j
            continue

        # دریافت فایل تصویری (هم بلوکی و هم تک‌خطی کاملاً طبیعی)
        if "فایل تصویری" in n and ("گرفتی" in n or "دریافت" in n or "آپلود" in n):
            m_up_path = re.search(r'آدرس\s*[«"]([^»"]+)[»"]', raw)
            up_path = m_up_path.group(1).strip() if m_up_path else "/آپلود"
            if not up_path.startswith("/"):
                up_path = "/" + up_path
            rule = UploadRule(path=up_path, line=line_no)
            _apply_upload_clause(rule, raw, n)
            j = i + 1
            while j < len(srv_lines) and srv_lines[j][1] > indent:
                braw = srv_lines[j][2]
                bn = normalize_line(braw)
                _apply_upload_clause(rule, braw, bn)
                j += 1
            srv.upload_rules.append(rule)
            i = j
            continue

        raise HadiSyntaxError(
            file_path, line_no,
            f"دستور سرور «{raw}» شناخته نشد.",
            "مثال: «سرور را روی پورت ۸۰۰۰ روشن کن.» یا «هر گاه از کاربر فایل تصویری گرفتی:»"
        )

def parse_file(file_path: str) -> HadiProgram:
    raw_lines = open(file_path, encoding="utf-8").read().splitlines()
    prog = HadiProgram()
    sections = []
    cur_mode = "logic"
    cur_items = []

    for line_no, line in enumerate(raw_lines, 1):
        expanded = line.replace("\t", "    ")
        stripped = expanded.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(expanded) - len(expanded.lstrip(" "))
        n = normalize_line(stripped)

        if indent == 0 and n.startswith("بخش وب"):
            if cur_items:
                sections.append((cur_mode, cur_items))
                cur_items = []
            cur_mode = "web"
            continue
        if indent == 0 and n.startswith("بخش سرور"):
            if cur_items:
                sections.append((cur_mode, cur_items))
                cur_items = []
            cur_mode = "server"
            continue
        if indent == 0 and (n.startswith("بخش مشترک") or n.startswith("بخش منطق")):
            if cur_items:
                sections.append((cur_mode, cur_items))
                cur_items = []
            cur_mode = "logic"
            continue

        cur_items.append((line_no, indent, stripped))

    if cur_items:
        sections.append((cur_mode, cur_items))

    state = {"last": None}
    for mode, items in sections:
        if mode == "web":
            _parse_web_lines(items, prog, file_path)
        elif mode == "server":
            _parse_server_lines(items, prog, file_path)
        else:
            stmts, _ = _parse_logic_block(items, 0, items[0][1], state, prog, file_path, allow_func=True)
            prog.logic.extend(stmts)

    return prog
