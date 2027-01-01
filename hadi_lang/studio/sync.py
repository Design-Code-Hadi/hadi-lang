import re
from hadi_lang.frontend.normalizer import normalize_line
from hadi_lang.frontend.parser import parse_file
from hadi_lang.ir.nodes import HadiProgram, WebSection, WebItem

FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

HEX_TO_FA = {
    "#ffffff": "سفید",
    "#111111": "سیاه",
    "#2563eb": "آبی",
    "#dc2626": "قرمز",
    "#16a34a": "سبز",
    "#eab308": "زرد",
    "#e5e7eb": "خاکستری",
    "#f97316": "نارنجی",
    "#7c3aed": "بنفش",
    "#ec4899": "صورتی",
}

SIDE_TO_FA = {
    "right": "سمت راست",
    "center": "وسط",
    "left": "سمت چپ",
}

def fa_num(n) -> str:
    return str(int(n)).translate(FA_DIGITS)

def program_to_visual_model(prog: HadiProgram):
    sections = []
    for sec in prog.web_sections:
        sections.append({
            "kind": getattr(sec, "kind", "section"),
            "w": sec.w,
            "h": sec.h,
            "bg": sec.bg,
            "right": [vars(x) for x in sec.right],
            "center": [vars(x) for x in sec.center],
            "left": [vars(x) for x in sec.left],
        })
    return {
        "page_title": prog.page_title,
        "sections": sections,
        "states": [st.name for st in prog.web_states],
        "events": [ev.button_label for ev in prog.web_events],
    }

def _extract_preserved_parts(raw_text: str):
    lines = raw_text.splitlines()
    other_blocks = []
    web_states = []
    web_events = []

    i = 0
    cur_other = []
    in_web = False

    while i < len(lines):
        raw = lines[i]
        expanded = raw.replace("\t", "    ")
        stripped = expanded.strip()
        indent = len(expanded) - len(expanded.lstrip(" "))
        n = normalize_line(stripped)

        if indent == 0 and n.startswith("بخش "):
            if cur_other:
                other_blocks.append("\n".join(cur_other).rstrip())
                cur_other = []
            if n.startswith("بخش وب"):
                in_web = True
                i += 1
                continue
            else:
                in_web = False
                cur_other.append(raw)
                i += 1
                continue

        if not in_web:
            if stripped or cur_other:
                cur_other.append(raw)
            i += 1
            continue

        # داخل بخش وب: حالت‌ها و رویدادهای کلیک را دقیق حفظ می‌کنیم
        if n.startswith("حالت "):
            web_states.append("    " + stripped)
            i += 1
            continue

        if re.match(r'^(?:اگر|هر\s*وقت|وقتی)\s+روی\s+(?:این\s+)?دکمه\s*[«"][^»"]+[»"]\s+کلیک\s+شد\s*:$', n):
            ev_lines = [raw]
            ev_indent = indent
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                nxt_exp = nxt.replace("\t", "    ")
                nxt_strip = nxt_exp.strip()
                nxt_ind = len(nxt_exp) - len(nxt_exp.lstrip(" "))
                if not nxt_strip:
                    ev_lines.append("")
                    j += 1
                    continue
                if nxt_ind <= ev_indent:
                    break
                ev_lines.append(nxt)
                j += 1
            web_events.append("\n".join(ev_lines).rstrip())
            i = j
            continue

        i += 1

    if cur_other:
        other_blocks.append("\n".join(cur_other).rstrip())

    return other_blocks, web_states, web_events

def _clean_single_line(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\r", " ").replace("\n", " ")).strip()

def regenerate_hadi_source(raw_text: str, prog: HadiProgram, renamed_button=None) -> str:
    other_blocks, web_states, web_events = _extract_preserved_parts(raw_text)

    if renamed_button:
        old_lbl, new_lbl = renamed_button
        if old_lbl and new_lbl and old_lbl != new_lbl:
            updated_events = []
            for ev in web_events:
                first, *rest = ev.splitlines()
                first_new = first.replace(f"«{old_lbl}»", f"«{new_lbl}»").replace(f'"{old_lbl}"', f'"{new_lbl}"')
                updated_events.append("\n".join([first_new] + rest))
            web_events = updated_events

    out_parts = [b for b in other_blocks if b.strip()]

    web_lines = ["بخش وب:"]
    if web_states:
        web_lines.extend(web_states)
        web_lines.append("")

    title = _clean_single_line(prog.page_title) or "سایت زبان هادی"
    web_lines.append("    یک عنوان اصلی برای صفحه بساز:")
    web_lines.append(f"        {title}")
    web_lines.append("")

    for sec in prog.web_sections:
        if getattr(sec, "kind", "section") == "divider":
            c_fa = HEX_TO_FA.get(sec.bg.lower())
            thick_part = f" با ضخامت {fa_num(sec.h)} پیکسل" if sec.h and sec.h != 2 else ""
            if c_fa:
                web_lines.append(f"    یک خط {c_fa} جداکننده{thick_part} قرار بده.")
            else:
                web_lines.append(f"    یک خط جداکننده با رنگ {sec.bg}{thick_part} قرار بده.")
            web_lines.append("")
            continue
        bg_val = HEX_TO_FA.get(sec.bg.lower(), sec.bg)
        if sec.h and sec.h > 0:
            web_lines.append(
                f"    یک بخش با ابعاد {fa_num(sec.w)} در {fa_num(sec.h)} پیکسل و بک گراند {bg_val} بساز:"
            )
        else:
            web_lines.append(
                f"    یک بخش با عرض {fa_num(sec.w)} پیکسل و بک گراند {bg_val} بساز:"
            )
        for col_name in ("right", "center", "left"):
            side_fa = SIDE_TO_FA[col_name]
            for item in getattr(sec, col_name):
                if item.kind == "img":
                    src = _clean_single_line(item.src) or "./hp.webp"
                    web_lines.append(
                        f"        تصویر {src} را با ابعاد {fa_num(item.w)} در {fa_num(item.h)} در {side_fa} قرار بده."
                    )
                elif item.kind == "h2":
                    txt = _clean_single_line(item.text) or "تیتر جدید"
                    web_lines.append(f"        یک تیتر در {side_fa} بنویس:")
                    web_lines.append(f"            {txt}")
                elif item.kind == "p":
                    txt = _clean_single_line(item.text) or "متن جدید"
                    web_lines.append(f"        یک پاراگراف در {side_fa} بنویس:")
                    web_lines.append(f"            {txt}")
                elif item.kind == "button":
                    lbl = _clean_single_line(item.text) or "دکمه"
                    c_fa = HEX_TO_FA.get(item.color.lower())
                    if c_fa:
                        web_lines.append(
                            f"        یک دکمه {c_fa} در {side_fa} بساز و رویش بنویس «{lbl}»."
                        )
                    else:
                        web_lines.append(
                            f"        یک دکمه با رنگ {item.color} در {side_fa} بساز و رویش بنویس «{lbl}»."
                        )
                elif item.kind == "divider":
                    c_fa = HEX_TO_FA.get(item.color.lower())
                    thick_part = f" با ضخامت {fa_num(item.h)} پیکسل" if item.h and item.h != 2 else ""
                    if c_fa:
                        web_lines.append(
                            f"        یک خط {c_fa} جداکننده{thick_part} در {side_fa} قرار بده."
                        )
                    else:
                        web_lines.append(
                            f"        یک خط جداکننده با رنگ {item.color}{thick_part} در {side_fa} قرار بده."
                        )
        web_lines.append("")

    if web_events:
        for ev in web_events:
            web_lines.append(ev)
            web_lines.append("")

    out_parts.append("\n".join(web_lines).rstrip())
    return "\n\n".join(out_parts) + "\n"

def apply_visual_action(file_path: str, action: str, payload: dict):
    raw_text = open(file_path, encoding="utf-8").read()
    prog = parse_file(file_path)
    renamed_button = None

    if action == "update_title":
        prog.page_title = _clean_single_line(payload.get("title", "")) or "سایت زبان هادی"

    elif action == "add_section":
        sec = WebSection(
            w=int(payload.get("w", 800)),
            h=int(payload.get("h", 360)),
            bg=str(payload.get("bg", "#ffffff")),
        )
        sec.right.append(WebItem(kind="h2", text="بخش جدید"))
        sec.right.append(WebItem(kind="p", text="روی این متن کلیک کنید تا در لحظه ویرایش شود."))
        prog.web_sections.append(sec)

    elif action == "update_section":
        sec_idx = int(payload["sec"])
        sec = prog.web_sections[sec_idx]
        if "w" in payload: sec.w = max(120, int(payload["w"]))
        if "h" in payload:
            min_sh = 1 if getattr(sec, "kind", "section") == "divider" else 0
            sec.h = max(min_sh, int(payload["h"]))
        if "bg" in payload: sec.bg = str(payload["bg"])

    elif action == "delete_section":
        sec_idx = int(payload["sec"])
        if 0 <= sec_idx < len(prog.web_sections):
            prog.web_sections.pop(sec_idx)

    elif action == "add_item":
        sec_idx = int(payload.get("sec", 0))
        if not prog.web_sections:
            prog.web_sections.append(WebSection(w=800, h=400, bg="#ffffff"))
        sec = prog.web_sections[min(sec_idx, len(prog.web_sections) - 1)]
        col = payload.get("col", "left")
        if col not in ("right", "center", "left"):
            col = "left"
        kind = payload.get("kind", "p")
        if kind == "h2":
            item = WebItem(kind="h2", text="تیتر جدید")
        elif kind == "button":
            item = WebItem(kind="button", text="دکمه جدید", color="#2563eb")
        elif kind == "img":
            item = WebItem(kind="img", src="./hp.webp", w=320, h=320)
        elif kind == "divider":
            item = WebItem(kind="divider", h=2, color="#111111")
        else:
            item = WebItem(kind="p", text="متن جدید نوشته شده با استودیوی زبان هادی.")
        getattr(sec, col).append(item)

    elif action == "update_item":
        sec_idx = int(payload["sec"])
        col = payload["col"]
        idx = int(payload["idx"])
        sec = prog.web_sections[sec_idx]
        col_list = getattr(sec, col)
        item = col_list[idx]

        if item.kind == "button" and "text" in payload:
            old_lbl = item.text
            new_lbl = _clean_single_line(payload["text"]) or "دکمه"
            if old_lbl != new_lbl:
                renamed_button = (old_lbl, new_lbl)
            item.text = new_lbl
        elif "text" in payload:
            item.text = _clean_single_line(payload["text"])

        if "src" in payload:
            item.src = _clean_single_line(payload["src"]) or "./hp.webp"
        if "w" in payload:
            item.w = max(32, int(payload["w"]))
        if "h" in payload:
            min_h = 1 if item.kind == "divider" else 32
            item.h = max(min_h, int(payload["h"]))
        if "color" in payload:
            item.color = str(payload["color"])

        new_col = payload.get("new_col", col)
        if new_col in ("right", "center", "left") and new_col != col:
            col_list.pop(idx)
            getattr(sec, new_col).append(item)

    elif action == "delete_item":
        sec_idx = int(payload["sec"])
        col = payload["col"]
        idx = int(payload["idx"])
        col_list = getattr(prog.web_sections[sec_idx], col)
        if 0 <= idx < len(col_list):
            col_list.pop(idx)

    else:
        raise RuntimeError(f"عملیات بصری «{action}» ناشناخته است.")

    new_code = regenerate_hadi_source(raw_text, prog, renamed_button=renamed_button)
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(new_code)
    reparsed = parse_file(file_path)
    return new_code, reparsed
