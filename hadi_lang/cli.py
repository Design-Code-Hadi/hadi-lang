import sys, os
from hadi_lang.frontend.parser import parse_file, HadiSyntaxError
from hadi_lang.runtime.interpreter import run_program
from hadi_lang.backends.llvm_gen import build_native, build_server_native
from hadi_lang.backends.web_gen import build_web, serve_dev
from hadi_lang.backends.server_gen import serve_dev_server, build_shared_host
from hadi_lang.studio.server import serve_studio

VERSION = "0.7.3"

def help_text():
    print(f"""زبان برنامه‌نویسی هادی — نسخه {VERSION}
دستورات:
  hadi studio [فایل.Hadi] [--port 7000]        باز کردن استودیوی زنده دوطرفه در مرورگر
  hadi check <فایل.Hadi>                       بررسی خطاهای فایل بدون اجرا
  hadi run <فایل.Hadi> [--port 8000]           اجرای فوری (منطق / وب / سرور زنده)
  hadi dev <فایل.Hadi> [--port 8080]           پیش‌نمایش زنده با Hot Reload
  hadi build <فایل.Hadi> --target web          خروجی وب + WebAssembly واقعی LLVM
  hadi build <فایل.Hadi> --target native       فایل اجرایی مستقیم LLVM (build/app)
  hadi build <فایل.Hadi> --target vps          سرور بومی مستقل LLVM (build/hadi_server)
  hadi build <فایل.Hadi> --target shared-host  خروجی بدون وابستگی برای هاست اشتراکی (PHP)""")

def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        help_text()
        return
    if args[0] in ("-v", "--version"):
        print(f"Hadi Programming Language v{VERSION}")
        return

    cmd = args[0]
    port = int(args[args.index("--port") + 1]) if "--port" in args else None

    if cmd == "studio":
        default_file = None
        if len(args) >= 2 and not args[1].startswith("--"):
            default_file = args[1]
        serve_studio(root_dir=".", default_file=default_file, port=port or 7000)
        return

    if len(args) < 2:
        print("خطا: نام فایل .Hadi را وارد نکردید.")
        return
    src = args[1]

    try:
        prog = parse_file(src)
        if cmd == "check":
            srv_routes = len(prog.server.routes) if prog.server else 0
            srv_uploads = len(prog.server.upload_rules) if prog.server else 0
            print(
                f"بررسی موفق: {src} "
                f"(توابع: {len(prog.functions)} | منطق: {len(prog.logic)} | "
                f"وب: {len(prog.web_sections)} | مسیرهای سرور: {srv_routes} | آپلود: {srv_uploads})"
            )
        elif cmd == "run":
            if prog.server:
                serve_dev_server(prog, port_override=port)
            elif prog.web_sections and not prog.logic:
                serve_dev(src, port=port or 8080)
            elif prog.logic or prog.functions:
                run_program(prog)
        elif cmd == "dev":
            if prog.server:
                serve_dev_server(prog, port_override=port)
            else:
                serve_dev(src, port=port or 8080)
        elif cmd == "build":
            if "--target" in args:
                target = args[args.index("--target") + 1]
            elif prog.server:
                target = "vps"
            elif prog.web_sections:
                target = "web"
            else:
                target = "native"

            if target == "web":
                html_out, ll_out, wasm_out = build_web(prog, src)
                if ll_out and wasm_out:
                    print(f"کد میانی LLVM (وب) ساخته شد -> {ll_out}")
                    print(f"فایل WebAssembly واقعی ساخته شد -> {wasm_out} ({os.path.getsize(wasm_out)} بایت)")
                print(f"خروجی وب ساخته شد -> {html_out}")
            elif target == "native":
                ll, bin_path = build_native(prog)
                print(f"کد میانی LLVM ساخته شد -> {ll}")
                print(f"فایل اجرایی مستقیم (صفر و یک) ساخته شد -> {bin_path}")
            elif target in ("vps", "server"):
                ll, bin_path = build_server_native(prog)
                print(f"کد میانی LLVM (سرور) ساخته شد -> {ll}")
                print(f"سرور بومی مستقل (صفر و یک) ساخته شد -> {bin_path} ({os.path.getsize(bin_path)} بایت)")
            elif target in ("shared-host", "php"):
                php_out = build_shared_host(prog)
                print(f"خروجی آماده هاست اشتراکی (cPanel/DirectAdmin) ساخته شد -> {php_out}")
            else:
                print(f"هدف «{target}» نامعتبر است (مقادیر مجاز: web, native, vps, shared-host)")
        else:
            print(f"دستور ناشناخته: {cmd}")
            help_text()
    except (HadiSyntaxError, RuntimeError, FileNotFoundError) as e:
        print(e)
        sys.exit(1)

if __name__ == "__main__":
    main()
