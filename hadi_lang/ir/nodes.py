from dataclasses import dataclass, field
from typing import List, Optional, Union

@dataclass
class Num:
    value: int

@dataclass
class Var:
    name: str

@dataclass
class BinOp:
    op: str
    left: "Expr"
    right: "Expr"

@dataclass
class Call:
    name: str
    args: List["Expr"]
    line: int

Expr = Union[Num, Var, BinOp, Call]

@dataclass
class Assign:
    name: str
    expr: Expr
    line: int

@dataclass
class PrintExpr:
    expr: Expr
    line: int

@dataclass
class PrintStr:
    text: str
    line: int

@dataclass
class ReturnStmt:
    expr: Expr
    line: int

@dataclass
class IfStmt:
    cond: Expr
    then_body: List["Stmt"]
    else_body: List["Stmt"]
    line: int

@dataclass
class RepeatStmt:
    count: Expr
    body: List["Stmt"]
    line: int

@dataclass
class WhileStmt:
    cond: Expr
    body: List["Stmt"]
    line: int

Stmt = Union[Assign, PrintExpr, PrintStr, ReturnStmt, IfStmt, RepeatStmt, WhileStmt]

@dataclass
class FuncDef:
    name: str
    params: List[str]
    body: List[Stmt]
    line: int

@dataclass
class WebState:
    name: str
    init: Expr
    line: int

@dataclass
class WebEvent:
    button_label: str
    body: List[Stmt]
    line: int

@dataclass
class WebItem:
    kind: str
    text: str = ""
    src: str = ""
    w: int = 300
    h: int = 300
    color: str = "#16a34a"

@dataclass
class WebSection:
    w: int = 800
    h: int = 600
    bg: str = "#ffffff"
    kind: str = "section"
    right: List[WebItem] = field(default_factory=list)
    center: List[WebItem] = field(default_factory=list)
    left: List[WebItem] = field(default_factory=list)

@dataclass
class ServerRoute:
    path: str
    response_text: str
    is_json: bool = False
    line: int = 0

@dataclass
class UploadRule:
    path: str = "/آپلود"
    convert_to_webp: bool = False
    quality: int = 85
    replace_original: bool = True
    only_if_not_webp: bool = True
    response_text: str = "تصویر با موفقیت پردازش و ذخیره شد."
    line: int = 0

@dataclass
class ServerSpec:
    port: int = 8000
    routes: List[ServerRoute] = field(default_factory=list)
    upload_rules: List[UploadRule] = field(default_factory=list)

@dataclass
class HadiProgram:
    functions: List[FuncDef] = field(default_factory=list)
    logic: List[Stmt] = field(default_factory=list)
    page_title: str = "سایت زبان هادی"
    web_sections: List[WebSection] = field(default_factory=list)
    web_states: List[WebState] = field(default_factory=list)
    web_events: List[WebEvent] = field(default_factory=list)
    server: Optional[ServerSpec] = None
