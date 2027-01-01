from dataclasses import dataclass, field
from typing import List, Union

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

Expr = Union[Num, Var, BinOp]

@dataclass
class Assign:
    name: str
    expr: Expr
    line: int

@dataclass
class PrintNum:
    expr: Expr
    line: int

@dataclass
class WebItem:
    kind: str  # img, h2, p, button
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
    right: List[WebItem] = field(default_factory=list)
    center: List[WebItem] = field(default_factory=list)
    left: List[WebItem] = field(default_factory=list)

@dataclass
class HadiProgram:
    logic: List[Union[Assign, PrintNum]] = field(default_factory=list)
    page_title: str = "سایت زبان هادی"
    web_sections: List[WebSection] = field(default_factory=list)
