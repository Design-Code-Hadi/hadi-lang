import re

TRANS_TABLE = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك\u200c",
    "01234567890123456789یک ",
)

def normalize_line(text: str) -> str:
    text = text.translate(TRANS_TABLE)
    return re.sub(r"\s+", " ", text).strip()

def clean_var_name(raw: str) -> str:
    s = normalize_line(raw).rstrip(".،")
    for prefix in ("مقدار ", "متغیر ", "عدد ", "ثابت "):
        if s.startswith(prefix):
            s = s[len(prefix):].strip()
    return re.sub(r"\s+", "_", s)
