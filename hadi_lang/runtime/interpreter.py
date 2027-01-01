from hadi_lang.ir.nodes import (
    HadiProgram, Assign, PrintExpr, PrintStr, ReturnStmt,
    IfStmt, RepeatStmt, WhileStmt, Num, Var, BinOp, Call
)

class _ReturnSignal(Exception):
    def __init__(self, value: int):
        self.value = value

def _eval(expr, env, funcs, line):
    if isinstance(expr, Num):
        return expr.value
    if isinstance(expr, Var):
        if expr.name not in env:
            raise RuntimeError(f"[خطای اجرا - خط {line}] متغیر «{expr.name}» تعریف نشده است!")
        return env[expr.name]
    if isinstance(expr, BinOp):
        a = _eval(expr.left, env, funcs, line)
        b = _eval(expr.right, env, funcs, line)
        if expr.op == "+": return a + b
        if expr.op == "-": return a - b
        if expr.op == "*": return a * b
        if expr.op == "/":
            if b == 0:
                raise RuntimeError(f"[خطای اجرا - خط {line}] تقسیم بر صفر مجاز نیست!")
            return int(a / b)
        if expr.op == "%":
            if b == 0:
                raise RuntimeError(f"[خطای اجرا - خط {line}] باقیمانده بر صفر مجاز نیست!")
            return a - int(a / b) * b
        if expr.op == "==": return 1 if a == b else 0
        if expr.op == "!=": return 1 if a != b else 0
        if expr.op == ">": return 1 if a > b else 0
        if expr.op == "<": return 1 if a < b else 0
        if expr.op == ">=": return 1 if a >= b else 0
        if expr.op == "<=": return 1 if a <= b else 0
    if isinstance(expr, Call):
        if expr.name not in funcs:
            raise RuntimeError(f"[خطای اجرا - خط {expr.line}] کار «{expr.name}» تعریف نشده است!")
        fn = funcs[expr.name]
        if len(expr.args) != len(fn.params):
            raise RuntimeError(
                f"[خطای اجرا - خط {expr.line}] کار «{expr.name}» به {len(fn.params)} ورودی نیاز دارد اما {len(expr.args)} ورودی داده شده است."
            )
        local_env = {}
        for p, arg in zip(fn.params, expr.args):
            local_env[p] = _eval(arg, env, funcs, expr.line)
        try:
            _exec_block(fn.body, local_env, funcs)
        except _ReturnSignal as sig:
            return sig.value
        return 0
    raise RuntimeError(f"[خطای اجرا - خط {line}] عبارت نامعتبر است.")

def _exec_block(stmts, env, funcs):
    for stmt in stmts:
        if isinstance(stmt, Assign):
            env[stmt.name] = _eval(stmt.expr, env, funcs, stmt.line)
        elif isinstance(stmt, PrintExpr):
            print(_eval(stmt.expr, env, funcs, stmt.line))
        elif isinstance(stmt, PrintStr):
            print(stmt.text)
        elif isinstance(stmt, ReturnStmt):
            raise _ReturnSignal(_eval(stmt.expr, env, funcs, stmt.line))
        elif isinstance(stmt, IfStmt):
            if _eval(stmt.cond, env, funcs, stmt.line) != 0:
                _exec_block(stmt.then_body, env, funcs)
            elif stmt.else_body:
                _exec_block(stmt.else_body, env, funcs)
        elif isinstance(stmt, RepeatStmt):
            times = _eval(stmt.count, env, funcs, stmt.line)
            for _ in range(max(0, times)):
                _exec_block(stmt.body, env, funcs)
        elif isinstance(stmt, WhileStmt):
            while _eval(stmt.cond, env, funcs, stmt.line) != 0:
                _exec_block(stmt.body, env, funcs)

def run_program(prog: HadiProgram):
    funcs = {fn.name: fn for fn in prog.functions}
    _exec_block(prog.logic, {}, funcs)
