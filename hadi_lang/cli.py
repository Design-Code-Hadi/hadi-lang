import sys, os
from hadi_lang.frontend.parser import parse_file, HadiSyntaxError
from hadi_lang.runtime.interpreter import run_program
from hadi_lang.backends.llvm_gen import build_native
from hadi_lang.backends.web_gen import build_web, serve_dev

VERSION = "0.5.0"

def help_text():
    print(f"""زبان برنامه‌نویسی هادی — نسخه {VERSION}
دستورات:
  hadi check <فایل.Hadi>                  بررسی خطاهای فایل بدون اجرا
  hadi run <فایل.Hadi>                    اجرای فوری (مفسر منطقی یا سرور زنده وب)
  hadi dev <فایل.Hadi> [--port 8080]      پیش‌نمایش زنده وب با Hot Reload و WebAssembly
  hadi build <فایل.Hadi> --target web     ساخت خروجی وب + فایل باینری WebAssembly (dist/app.wasm)
  hadi build <فایل.Hadi> --target native  کامپایل مستقیم با LLVM به فایل صفر و یک (build/app)""")

def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        help_text()
        return
    if args[0] in ("-v", "--version"):
        print(f"Hadi Programming Language v{VERSION}")
        return

    cmd = args[0]
    if len(args) < 2:
        print("خطا: نام فایل .Hadi را وارد نکردید.")
        return
    src = args[1]

    try:
        prog = parse_file(src)
        if cmd == "check":
            print(
                f"بررسی موفق: {src} "
                f"(توابع: {len(prog.functions)} | حالت‌ها: {len(prog.web_states)} | "
                f"رویدادها: {len(prog.web_events)} | منطق: {len(prog.logic)} | بخش‌های وب: {len(prog.web_sections)})"
            )
        elif cmd == "run":
            if prog.web_sections and not prog.logic:
                serve_dev(src)
            elif prog.logic or prog.functions:
                run_program(prog)
        elif cmd == "dev":
            port = 8080
            if "--port" in args:
                port = int(args[args.index("--port") + 1])
            serve_dev(src, port=port)
        elif cmd == "build":
            target = "native" if (prog.logic or prog.functions) and not prog.web_sections else "web"
            if "--target" in args:
                target = args[args.index("--target") + 1]
            if target == "web":
                html_out, ll_out, wasm_out = build_web(prog, src)
                if ll_out and wasm_out:
                    size = os.path.getsize(wasm_out)
                    print(f"کد میانی LLVM (وب) ساخته شد -> {ll_out}")
                    print(f"فایل WebAssembly واقعی ساخته شد -> {wasm_out} ({size} بایت)")
                print(f"خروجی وب ساخته شد -> {html_out}")
            elif target == "native":
                ll, bin_path = build_native(prog)
                print(f"کد میانی LLVM ساخته شد -> {ll}")
                print(f"فایل اجرایی مستقیم (صفر و یک) ساخته شد -> {bin_path}")
            else:
                print(f"هدف «{target}» هنوز پشتیبانی نمی‌شود (مقادیر مجاز: web, native)")
        else:
            print(f"دستور ناشناخته: {cmd}")
            help_text()
    except (HadiSyntaxError, RuntimeError, FileNotFoundError) as e:
        print(e)
        sys.exit(1)

if __name__ == "__main__":
    main()
