from hadi_lang.ir.nodes import HadiProgram, Assign, PrintNum, Num, Var, BinOp

def _eval(expr, env, line):
    if isinstance(expr, Num):
        return expr.value
    if isinstance(expr, Var):
        if expr.name not in env:
            raise RuntimeError(f"[خطای اجرا - خط {line}] متغیر «{expr.name}» تعریف نشده است!")
        return env[expr.name]
    if isinstance(expr, BinOp):
        a = _eval(expr.left, env, line)
        b = _eval(expr.right, env, line)
        if expr.op == "+": return a + b
        if expr.op == "-": return a - b
        if expr.op == "*": return a * b
        if expr.op == "/": return a // b
    raise RuntimeError("عبارت نامعتبر")

def run_program(prog: HadiProgram):
    env = {}
    for stmt in prog.logic:
        if isinstance(stmt, Assign):
            env[stmt.name] = _eval(stmt.expr, env, stmt.line)
        elif isinstance(stmt, PrintNum):
            print(_eval(stmt.expr, env, stmt.line))
