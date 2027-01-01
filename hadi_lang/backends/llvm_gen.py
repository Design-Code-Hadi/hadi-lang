import os, subprocess
from hadi_lang.ir.nodes import HadiProgram, Assign, PrintNum, Num, Var, BinOp

def build_native(prog: HadiProgram, out_dir: str = "build"):
    os.makedirs(out_dir, exist_ok=True)
    ir = [
        'declare i32 @printf(ptr, ...)',
        '@.fmt = private unnamed_addr constant [4 x i8] c"%d\\0A\\00"',
        'define i32 @main() {'
    ]
    vars_map = {}
    reg = [0]

    def new_reg():
        reg[0] += 1
        return f"%r{reg[0]}"

    def emit_expr(expr, line):
        if isinstance(expr, Num):
            return str(expr.value)
        if isinstance(expr, Var):
            if expr.name not in vars_map:
                raise RuntimeError(f"[خطای کامپایل LLVM - خط {line}] متغیر «{expr.name}» تعریف نشده است!")
            r = new_reg()
            ir.append(f"  {r} = load i32, ptr {vars_map[expr.name]}")
            return r
        if isinstance(expr, BinOp):
            v1 = emit_expr(expr.left, line)
            v2 = emit_expr(expr.right, line)
            op_map = {"+": "add", "-": "sub", "*": "mul", "/": "sdiv"}
            r = new_reg()
            ir.append(f"  {r} = {op_map[expr.op]} i32 {v1}, {v2}")
            return r
        raise RuntimeError("عبارت نامعتبر")

    for stmt in prog.logic:
        if isinstance(stmt, Assign):
            val = emit_expr(stmt.expr, stmt.line)
            if stmt.name not in vars_map:
                ptr = new_reg()
                vars_map[stmt.name] = ptr
                ir.append(f"  {ptr} = alloca i32")
            ir.append(f"  store i32 {val}, ptr {vars_map[stmt.name]}")
        elif isinstance(stmt, PrintNum):
            val = emit_expr(stmt.expr, stmt.line)
            ir.append(f"  call i32 (ptr, ...) @printf(ptr @.fmt, i32 {val})")

    ir.append("  ret i32 0")
    ir.append("}")

    ll_path = os.path.join(out_dir, "out.ll")
    bin_path = os.path.join(out_dir, "app")
    with open(ll_path, "w", encoding="utf-8") as f:
        f.write("\n".join(ir) + "\n")

    subprocess.run(["clang", "-Wno-override-module", ll_path, "-o", bin_path], check=True)
    return ll_path, bin_path
