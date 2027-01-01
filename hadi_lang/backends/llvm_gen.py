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

class _LLVMEmitter:
    def __init__(self, prog: HadiProgram, wasm_mode: bool = False):
        self.prog = prog
        self.wasm_mode = wasm_mode
        self.counter = 0
        self.str_cache = {}
        self.web_strings = []
        self.funcs_ir = []
        self.global_state_map = {}

        if wasm_mode:
            self.globals_ir = [
                'target triple = "wasm32-unknown-unknown"',
                'declare void @hadi_web_log_num(i32)',
                'declare void @hadi_web_log_str(i32)',
            ]
        else:
            self.globals_ir = [
                'declare i32 @printf(ptr, ...)',
                'declare i32 @puts(ptr)',
                '@.fmt_int = private unnamed_addr constant [4 x i8] c"%d\\0A\\00"',
            ]

        self.fn_map = {}
        for idx, fn in enumerate(prog.functions, 1):
            self.fn_map[fn.name] = (f"@hadi_fn_{idx}", len(fn.params))

    def fresh(self, prefix="r"):
        self.counter += 1
        return f"%{prefix}{self.counter}"

    def fresh_lbl(self, prefix):
        self.counter += 1
        return f"{prefix}_{self.counter}"

    def intern_str(self, text: str):
        if self.wasm_mode:
            if text not in self.str_cache:
                self.str_cache[text] = len(self.web_strings)
                self.web_strings.append(text)
            return self.str_cache[text]
        if text not in self.str_cache:
            sid = f"@.str.{len(self.str_cache) + 1}"
            lit, length = _llvm_cstr(text)
            self.globals_ir.append(f"{sid} = private unnamed_addr constant [{length} x i8] {lit}")
            self.str_cache[text] = sid
        return self.str_cache[text]

    def emit_function(self, llvm_name, params, stmts, ret_type="i32"):
        body = []
        sig_params = ", ".join(f"i32 %arg_{i}" for i in range(len(params)))
        body.append(f"define {ret_type} {llvm_name}({sig_params}) {{")
        body.append("entry:")

        vars_map = dict(self.global_state_map)
        local_names = set(params)
        _collect_vars(stmts, local_names)

        for v in sorted(local_names):
            if v in vars_map and v not in params:
                continue
            p = self.fresh("v")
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
                r = self.fresh()
                body.append(f"  {r} = load i32, ptr {vars_map[expr.name]}")
                return r
            if isinstance(expr, BinOp):
                v1 = emit_expr(expr.left, line)
                v2 = emit_expr(expr.right, line)
                if expr.op in ARITH_OPS:
                    r = self.fresh()
                    body.append(f"  {r} = {ARITH_OPS[expr.op]} i32 {v1}, {v2}")
                    return r
                if expr.op in CMP_OPS:
                    c = self.fresh("c")
                    r = self.fresh()
                    body.append(f"  {c} = icmp {CMP_OPS[expr.op]} i32 {v1}, {v2}")
                    body.append(f"  {r} = zext i1 {c} to i32")
                    return r
            if isinstance(expr, Call):
                if expr.name not in self.fn_map:
                    raise RuntimeError(f"[خطای کامپایل LLVM - خط {expr.line}] کار «{expr.name}» تعریف نشده است!")
                target_sym, expected_n = self.fn_map[expr.name]
                if len(expr.args) != expected_n:
                    raise RuntimeError(f"[خطای کامپایل LLVM - خط {expr.line}] تعداد ورودی‌های «{expr.name}» نادرست است!")
                eval_args = [f"i32 {emit_expr(a, expr.line)}" for a in expr.args]
                r = self.fresh()
                body.append(f"  {r} = call i32 {target_sym}({', '.join(eval_args)})")
                return r
            raise RuntimeError(f"[خطای کامپایل LLVM - خط {line}] عبارت نامعتبر است.")

        def emit_cond(expr, line):
            if isinstance(expr, BinOp) and expr.op in CMP_OPS:
                v1 = emit_expr(expr.left, line)
                v2 = emit_expr(expr.right, line)
                c = self.fresh("c")
                body.append(f"  {c} = icmp {CMP_OPS[expr.op]} i32 {v1}, {v2}")
                return c
            val = emit_expr(expr, line)
            c = self.fresh("c")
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
                    if self.wasm_mode:
                        body.append(f"  call void @hadi_web_log_num(i32 {val})")
                    else:
                        body.append(f"  call i32 (ptr, ...) @printf(ptr @.fmt_int, i32 {val})")
                elif isinstance(s, PrintStr):
                    sid = self.intern_str(s.text)
                    if self.wasm_mode:
                        body.append(f"  call void @hadi_web_log_str(i32 {sid})")
                    else:
                        body.append(f"  call i32 @puts(ptr {sid})")
                elif isinstance(s, ReturnStmt):
                    if ret_type == "void":
                        body.append("  ret void")
                    else:
                        val = emit_expr(s.expr, s.line)
                        body.append(f"  ret i32 {val}")
                    terminated = True
                elif isinstance(s, IfStmt):
                    c = emit_cond(s.cond, s.line)
                    lbl_then = self.fresh_lbl("then")
                    lbl_else = self.fresh_lbl("else")
                    lbl_end = self.fresh_lbl("endif")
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
                    idx_ptr = self.fresh("idx")
                    body.insert(2, f"  {idx_ptr} = alloca i32")
                    body.append(f"  store i32 0, ptr {idx_ptr}")
                    lbl_cond = self.fresh_lbl("rep_cond")
                    lbl_body = self.fresh_lbl("rep_body")
                    lbl_end = self.fresh_lbl("rep_end")
                    body.append(f"  br label %{lbl_cond}")
                    body.append(f"{lbl_cond}:")
                    cur = self.fresh()
                    body.append(f"  {cur} = load i32, ptr {idx_ptr}")
                    c = self.fresh("c")
                    body.append(f"  {c} = icmp slt i32 {cur}, {limit_val}")
                    body.append(f"  br i1 {c}, label %{lbl_body}, label %{lbl_end}")
                    body.append(f"{lbl_body}:")
                    b_term = emit_block(s.body)
                    if not b_term:
                        cur2 = self.fresh()
                        nxt = self.fresh()
                        body.append(f"  {cur2} = load i32, ptr {idx_ptr}")
                        body.append(f"  {nxt} = add i32 {cur2}, 1")
                        body.append(f"  store i32 {nxt}, ptr {idx_ptr}")
                        body.append(f"  br label %{lbl_cond}")
                    body.append(f"{lbl_end}:")
                elif isinstance(s, WhileStmt):
                    lbl_cond = self.fresh_lbl("whl_cond")
                    lbl_body = self.fresh_lbl("whl_body")
                    lbl_end = self.fresh_lbl("whl_end")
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
            body.append("  ret void" if ret_type == "void" else "  ret i32 0")
        body.append("}")
        self.funcs_ir.append("\n".join(body))

    def finish_ir(self):
        return "\n".join(self.globals_ir) + "\n\n" + "\n\n".join(self.funcs_ir) + "\n"

def build_native(prog: HadiProgram, out_dir: str = "build"):
    os.makedirs(out_dir, exist_ok=True)
    em = _LLVMEmitter(prog, wasm_mode=False)
    for fn in prog.functions:
        em.emit_function(em.fn_map[fn.name][0], fn.params, fn.body, ret_type="i32")
    em.emit_function("@main", [], prog.logic, ret_type="i32")

    ll_path = os.path.join(out_dir, "out.ll")
    bin_path = os.path.join(out_dir, "app")
    with open(ll_path, "w", encoding="utf-8") as f:
        f.write(em.finish_ir())

    subprocess.run(["clang", "-Wno-override-module", ll_path, "-o", bin_path], check=True)
    return ll_path, bin_path

def build_wasm(prog: HadiProgram, wasm_out_path: str, work_dir: str = "build"):
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(wasm_out_path)), exist_ok=True)

    em = _LLVMEmitter(prog, wasm_mode=True)
    state_names = []
    init_stmts = []

    for idx, st in enumerate(prog.web_states):
        gsym = f"@hadi_state_{idx}"
        em.globals_ir.append(f"{gsym} = global i32 0")
        em.global_state_map[st.name] = gsym
        state_names.append(st.name)
        init_stmts.append(Assign(name=st.name, expr=st.init, line=st.line))

    for fn in prog.functions:
        em.emit_function(em.fn_map[fn.name][0], fn.params, fn.body, ret_type="i32")

    em.emit_function("@hadi_init", [], init_stmts, ret_type="void")

    for idx in range(len(state_names)):
        em.funcs_ir.append(
            f"define i32 @hadi_get_{idx}() {{\nentry:\n  %v = load i32, ptr @hadi_state_{idx}\n  ret i32 %v\n}}"
        )
        em.funcs_ir.append(
            f"define void @hadi_set_{idx}(i32 %val) {{\nentry:\n  store i32 %val, ptr @hadi_state_{idx}\n  ret void\n}}"
        )

    for idx, ev in enumerate(prog.web_events):
        em.emit_function(f"@hadi_event_{idx}", [], ev.body, ret_type="void")

    ll_path = os.path.join(work_dir, "web.ll")
    obj_path = os.path.join(work_dir, "web.o")
    with open(ll_path, "w", encoding="utf-8") as f:
        f.write(em.finish_ir())

    subprocess.run(
        ["llc", "-mtriple=wasm32-unknown-unknown", "-filetype=obj", ll_path, "-o", obj_path],
        check=True,
    )
    subprocess.run(
        ["wasm-ld", "--no-entry", "--export-all", "--allow-undefined", obj_path, "-o", wasm_out_path],
        check=True,
    )
    return ll_path, wasm_out_path, state_names, em.web_strings

def build_server_native(prog: HadiProgram, out_dir: str = "build"):
    if prog.server is None:
        raise RuntimeError("هیچ «بخش سرور:» در این فایل تعریف نشده است!")
    os.makedirs(out_dir, exist_ok=True)
    srv = prog.server

    globals_ir = [
        'declare void @hadi_srv_init(i32)',
        'declare void @hadi_srv_add_route(ptr, ptr, i32)',
        'declare void @hadi_srv_set_upload(ptr, i32, i32, i32, i32, ptr)',
        'declare i32 @hadi_srv_start()',
    ]
    str_cache = {}

    def intern(text: str):
        if text not in str_cache:
            sid = f"@.s.{len(str_cache) + 1}"
            lit, length = _llvm_cstr(text)
            globals_ir.append(f"{sid} = private unnamed_addr constant [{length} x i8] {lit}")
            str_cache[text] = sid
        return str_cache[text]

    body = [
        "define i32 @main() {",
        "entry:",
        f"  call void @hadi_srv_init(i32 {srv.port})",
    ]

    for r in srv.routes:
        p_sym = intern(r.path)
        b_sym = intern(r.response_text)
        body.append(f"  call void @hadi_srv_add_route(ptr {p_sym}, ptr {b_sym}, i32 {1 if r.is_json else 0})")

    if srv.upload_rules:
        u = srv.upload_rules[0]
        up_sym = intern(u.path)
        resp_sym = intern(u.response_text)
        body.append(
            f"  call void @hadi_srv_set_upload(ptr {up_sym}, "
            f"i32 {1 if u.convert_to_webp else 0}, i32 {u.quality}, "
            f"i32 {1 if u.replace_original else 0}, i32 {1 if u.only_if_not_webp else 0}, ptr {resp_sym})"
        )

    body.append("  %rc = call i32 @hadi_srv_start()")
    body.append("  ret i32 %rc")
    body.append("}")

    ll_path = os.path.join(out_dir, "server.ll")
    bin_path = os.path.join(out_dir, "hadi_server")
    with open(ll_path, "w", encoding="utf-8") as f:
        f.write("\n".join(globals_ir) + "\n\n" + "\n".join(body) + "\n")

    rt_c = os.path.join(os.path.dirname(os.path.dirname(__file__)), "runtime", "hadi_server_rt.c")
    subprocess.run(["clang", "-O2", "-Wno-override-module", ll_path, rt_c, "-o", bin_path], check=True)
    return ll_path, bin_path
