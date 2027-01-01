import os, subprocess
from hadi_lang.ir.nodes import (
    HadiProgram, Assign, PrintExpr, PrintStr, ReturnStmt,
    IfStmt, RepeatStmt, WhileStmt, Num, Var, BinOp, Call
)

ARITH_OPS = {"+": "add", "-": "sub", "*": "mul", "/": "sdiv", "%": "srem"}
CMP_OPS = {"==": "eq", "!=": "ne", ">": "sgt", "<": "slt", ">=": "sge", "<=": "sle"}

def _llvm_cstr(text: str):
    raw = text.encode("utf-8") + b"\x00"
    esc = "".join(
        chr(b) if 32 <= b < 127 and chr(b) not in ('"', '\\') else f"\\{b:02X}"
        for b in raw
    )
    return f'c"{esc}"', len(raw)

def _collect_vars(stmts, found):
    for s in stmts:
        if isinstance(s, Assign):
            found.add(s.name)
        elif isinstance(s, IfStmt):
            _collect_vars(s.then_body, found)
            _collect_vars(s.else_body, found)
        elif isinstance(s, (RepeatStmt, WhileStmt)):
            _collect_vars(s.body, found)

def build_native(prog: HadiProgram, out_dir: str = "build"):
    os.makedirs(out_dir, exist_ok=True)
    globals_ir = [
        'declare i32 @printf(ptr, ...)',
        'declare i32 @puts(ptr)',
        '@.fmt_int = private unnamed_addr constant [4 x i8] c"%d\\0A\\00"',
    ]
    funcs_ir = []
    str_cache = {}
    counter = [0]

    def fresh(prefix="r"):
        counter[0] += 1
        return f"%{prefix}{counter[0]}"

    def fresh_lbl(prefix):
        counter[0] += 1
        return f"{prefix}_{counter[0]}"

    def intern_str(text: str):
        if text not in str_cache:
            sid = f"@.str.{len(str_cache) + 1}"
            lit, length = _llvm_cstr(text)
            globals_ir.append(f"{sid} = private unnamed_addr constant [{length} x i8] {lit}")
            str_cache[text] = sid
        return str_cache[text]

    fn_map = {}
    for idx, fn in enumerate(prog.functions, 1):
        fn_map[fn.name] = (f"@hadi_fn_{idx}", len(fn.params))

    def emit_function(llvm_name, params, stmts):
        body = []
        sig_params = ", ".join(f"i32 %arg_{i}" for i in range(len(params)))
        body.append(f"define i32 {llvm_name}({sig_params}) {{")
        body.append("entry:")

        var_names = set(params)
        _collect_vars(stmts, var_names)
        vars_map = {}
        for v in sorted(var_names):
            p = fresh("v")
            vars_map[v] = p
            body.append(f"  {p} = alloca i32")
            body.append(f"  store i32 0, ptr {p}")
        for i, pname in enumerate(params):
            body.append(f"  store i32 %arg_{i}, ptr {vars_map[pname]}")

        def emit_expr(expr, line):
            if isinstance(expr, Num):
                return str(expr.value)
            if isinstance(expr, Var):
                if expr.name not in vars_map:
                    raise RuntimeError(f"[خطای کامپایل LLVM - خط {line}] متغیر «{expr.name}» تعریف نشده است!")
                r = fresh()
                body.append(f"  {r} = load i32, ptr {vars_map[expr.name]}")
                return r
            if isinstance(expr, BinOp):
                v1 = emit_expr(expr.left, line)
                v2 = emit_expr(expr.right, line)
                if expr.op in ARITH_OPS:
                    r = fresh()
                    body.append(f"  {r} = {ARITH_OPS[expr.op]} i32 {v1}, {v2}")
                    return r
                if expr.op in CMP_OPS:
                    c = fresh("c")
                    r = fresh()
                    body.append(f"  {c} = icmp {CMP_OPS[expr.op]} i32 {v1}, {v2}")
                    body.append(f"  {r} = zext i1 {c} to i32")
                    return r
            if isinstance(expr, Call):
                if expr.name not in fn_map:
                    raise RuntimeError(f"[خطای کامپایل LLVM - خط {expr.line}] کار «{expr.name}» تعریف نشده است!")
                target_sym, expected_n = fn_map[expr.name]
                if len(expr.args) != expected_n:
                    raise RuntimeError(f"[خطای کامپایل LLVM - خط {expr.line}] تعداد ورودی‌های «{expr.name}» نادرست است!")
                eval_args = [f"i32 {emit_expr(a, expr.line)}" for a in expr.args]
                r = fresh()
                body.append(f"  {r} = call i32 {target_sym}({', '.join(eval_args)})")
                return r
            raise RuntimeError(f"[خطای کامپایل LLVM - خط {line}] عبارت نامعتبر است.")

        def emit_cond(expr, line):
            if isinstance(expr, BinOp) and expr.op in CMP_OPS:
                v1 = emit_expr(expr.left, line)
                v2 = emit_expr(expr.right, line)
                c = fresh("c")
                body.append(f"  {c} = icmp {CMP_OPS[expr.op]} i32 {v1}, {v2}")
                return c
            val = emit_expr(expr, line)
            c = fresh("c")
            body.append(f"  {c} = icmp ne i32 {val}, 0")
            return c

        def emit_block(block_stmts):
            terminated = False
            for s in block_stmts:
                if terminated:
                    break
                if isinstance(s, Assign):
                    val = emit_expr(s.expr, s.line)
                    body.append(f"  store i32 {val}, ptr {vars_map[s.name]}")
                elif isinstance(s, PrintExpr):
                    val = emit_expr(s.expr, s.line)
                    body.append(f"  call i32 (ptr, ...) @printf(ptr @.fmt_int, i32 {val})")
                elif isinstance(s, PrintStr):
                    sid = intern_str(s.text)
                    body.append(f"  call i32 @puts(ptr {sid})")
                elif isinstance(s, ReturnStmt):
                    val = emit_expr(s.expr, s.line)
                    body.append(f"  ret i32 {val}")
                    terminated = True
                elif isinstance(s, IfStmt):
                    c = emit_cond(s.cond, s.line)
                    lbl_then = fresh_lbl("then")
                    lbl_else = fresh_lbl("else")
                    lbl_end = fresh_lbl("endif")
                    if s.else_body:
                        body.append(f"  br i1 {c}, label %{lbl_then}, label %{lbl_else}")
                        body.append(f"{lbl_then}:")
                        t_term = emit_block(s.then_body)
                        if not t_term:
                            body.append(f"  br label %{lbl_end}")
                        body.append(f"{lbl_else}:")
                        e_term = emit_block(s.else_body)
                        if not e_term:
                            body.append(f"  br label %{lbl_end}")
                        if t_term and e_term:
                            terminated = True
                        else:
                            body.append(f"{lbl_end}:")
                    else:
                        body.append(f"  br i1 {c}, label %{lbl_then}, label %{lbl_end}")
                        body.append(f"{lbl_then}:")
                        t_term = emit_block(s.then_body)
                        if not t_term:
                            body.append(f"  br label %{lbl_end}")
                        body.append(f"{lbl_end}:")
                elif isinstance(s, RepeatStmt):
                    limit_val = emit_expr(s.count, s.line)
                    idx_ptr = fresh("idx")
                    body.insert(2, f"  {idx_ptr} = alloca i32")
                    body.append(f"  store i32 0, ptr {idx_ptr}")
                    lbl_cond = fresh_lbl("rep_cond")
                    lbl_body = fresh_lbl("rep_body")
                    lbl_end = fresh_lbl("rep_end")
                    body.append(f"  br label %{lbl_cond}")
                    body.append(f"{lbl_cond}:")
                    cur = fresh()
                    body.append(f"  {cur} = load i32, ptr {idx_ptr}")
                    c = fresh("c")
                    body.append(f"  {c} = icmp slt i32 {cur}, {limit_val}")
                    body.append(f"  br i1 {c}, label %{lbl_body}, label %{lbl_end}")
                    body.append(f"{lbl_body}:")
                    b_term = emit_block(s.body)
                    if not b_term:
                        cur2 = fresh()
                        nxt = fresh()
                        body.append(f"  {cur2} = load i32, ptr {idx_ptr}")
                        body.append(f"  {nxt} = add i32 {cur2}, 1")
                        body.append(f"  store i32 {nxt}, ptr {idx_ptr}")
                        body.append(f"  br label %{lbl_cond}")
                    body.append(f"{lbl_end}:")
                elif isinstance(s, WhileStmt):
                    lbl_cond = fresh_lbl("whl_cond")
                    lbl_body = fresh_lbl("whl_body")
                    lbl_end = fresh_lbl("whl_end")
                    body.append(f"  br label %{lbl_cond}")
                    body.append(f"{lbl_cond}:")
                    c = emit_cond(s.cond, s.line)
                    body.append(f"  br i1 {c}, label %{lbl_body}, label %{lbl_end}")
                    body.append(f"{lbl_body}:")
                    b_term = emit_block(s.body)
                    if not b_term:
                        body.append(f"  br label %{lbl_cond}")
                    body.append(f"{lbl_end}:")
            return terminated

        if not emit_block(stmts):
            body.append("  ret i32 0")
        body.append("}")
        funcs_ir.append("\n".join(body))

    for fn in prog.functions:
        emit_function(fn_map[fn.name][0], fn.params, fn.body)
    emit_function("@main", [], prog.logic)

    ll_path = os.path.join(out_dir, "out.ll")
    bin_path = os.path.join(out_dir, "app")
    with open(ll_path, "w", encoding="utf-8") as f:
        f.write("\n".join(globals_ir) + "\n\n" + "\n\n".join(funcs_ir) + "\n")

    subprocess.run(["clang", "-Wno-override-module", ll_path, "-o", bin_path], check=True)
    return ll_path, bin_path
