#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <sys/stat.h>
#include <sys/wait.h>

#define MAX_ROUTES 64
#define MAX_UPLOAD_BYTES (20 * 1024 * 1024)

typedef struct {
    const char *path;
    const char *body;
    int is_json;
} HadiRoute;

typedef struct {
    int enabled;
    const char *path;
    int convert_webp;
    int quality;
    int replace_orig;
    int only_if_not_webp;
    const char *resp_text;
} HadiUpload;

static int g_port = 8000;
static HadiRoute g_routes[MAX_ROUTES];
static int g_route_count = 0;
static HadiUpload g_upload = {0, "/آپلود", 1, 85, 1, 1, "تصویر پردازش شد."};
static volatile sig_atomic_t g_running = 1;
static int g_server_fd = -1;

static void on_sigint(int sig) {
    (void)sig;
    g_running = 0;
    if (g_server_fd >= 0) {
        close(g_server_fd);
        g_server_fd = -1;
    }
}

void hadi_srv_init(int port) {
    g_port = port > 0 ? port : 8000;
    g_route_count = 0;
    g_upload.enabled = 0;
}

void hadi_srv_add_route(const char *path, const char *body, int is_json) {
    if (g_route_count < MAX_ROUTES) {
        g_routes[g_route_count].path = path;
        g_routes[g_route_count].body = body;
        g_routes[g_route_count].is_json = is_json;
        g_route_count++;
    }
}

void hadi_srv_set_upload(const char *path, int convert_webp, int quality, int replace_orig, int only_if_not_webp, const char *resp_text) {
    g_upload.enabled = 1;
    g_upload.path = path;
    g_upload.convert_webp = convert_webp;
    g_upload.quality = quality > 0 && quality <= 100 ? quality : 85;
    g_upload.replace_orig = replace_orig;
    g_upload.only_if_not_webp = only_if_not_webp;
    g_upload.resp_text = resp_text;
}

static int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void url_decode(const char *src, char *dst, size_t dst_sz) {
    size_t j = 0;
    for (size_t i = 0; src[i] && j + 1 < dst_sz; i++) {
        if (src[i] == '%' && src[i + 1] && src[i + 2]) {
            int hi = hex_val(src[i + 1]);
            int lo = hex_val(src[i + 2]);
            if (hi >= 0 && lo >= 0) {
                dst[j++] = (char)((hi << 4) | lo);
                i += 2;
                continue;
            }
        }
        dst[j++] = src[i];
    }
    dst[j] = '\0';
}

static const char *mem_find(const char *hay, size_t hlen, const char *ndl, size_t nlen) {
    if (nlen == 0 || hlen < nlen) return NULL;
    for (size_t i = 0; i <= hlen - nlen; i++) {
        if (memcmp(hay + i, ndl, nlen) == 0) return hay + i;
    }
    return NULL;
}

static int ci_starts(const char *s, const char *prefix) {
    while (*prefix) {
        if (tolower((unsigned char)*s) != tolower((unsigned char)*prefix)) return 0;
        s++;
        prefix++;
    }
    return 1;
}

static int ends_with_ci(const char *s, const char *suf) {
    size_t ls = strlen(s), lf = strlen(suf);
    if (ls < lf) return 0;
    for (size_t i = 0; i < lf; i++) {
        if (tolower((unsigned char)s[ls - lf + i]) != tolower((unsigned char)suf[i])) return 0;
    }
    return 1;
}

static void send_all(int fd, const char *buf, size_t len) {
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(fd, buf + sent, len - sent, 0);
        if (n <= 0) break;
        sent += (size_t)n;
    }
}

static void send_http(int fd, int status, const char *status_text, const char *ctype, const char *body, size_t blen) {
    char hdr[512];
    int hlen = snprintf(
        hdr, sizeof(hdr),
        "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n",
        status, status_text, ctype, blen
    );
    send_all(fd, hdr, (size_t)hlen);
    if (blen > 0) send_all(fd, body, blen);
}

static void send_dashboard(int fd) {
    char html[8192];
    int pos = snprintf(
        html, sizeof(html),
        "<!DOCTYPE html><html lang=\"fa\" dir=\"rtl\"><head><meta charset=\"UTF-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>سرور بومی زبان هادی (LLVM)</title>"
        "<style>body{font-family:Tahoma,sans-serif;background:#f1f5f9;color:#0f172a;margin:0;padding:24px 16px;display:flex;justify-content:center}"
        ".card{background:#fff;max-width:560px;width:100%%;padding:24px;border-radius:16px;box-shadow:0 10px 30px rgba(0,0,0,.08)}"
        "h1{margin:0 0 10px;font-size:1.4rem}.badge{display:inline-block;background:#dcfce7;color:#166534;padding:4px 10px;border-radius:8px;font-size:.82rem;margin-bottom:14px}"
        "input,button{width:100%%;padding:12px;border-radius:10px;font-family:inherit;font-size:1rem;box-sizing:border-box}"
        "button{background:#16a34a;color:#fff;border:none;cursor:pointer;margin-top:10px}"
        "#res{margin-top:16px;background:#f8fafc;padding:12px;border-radius:10px;line-height:1.8;font-size:.92rem;display:none}"
        "img{max-width:100%%;border-radius:10px;margin-top:10px}a{color:#2563eb;text-decoration:none}</style></head><body>"
        "<div class=\"card\"><h1>سرور زبان برنامه‌نویسی هادی</h1>"
        "<div class=\"badge\">موتور بومی LLVM (صفر و یک مستقیم) — پورت %d</div>",
        g_port
    );

    if (g_route_count > 0) {
        pos += snprintf(html + pos, sizeof(html) - (size_t)pos, "<p><b>مسیرهای فعال سرور:</b> ");
        for (int i = 0; i < g_route_count && pos < (int)sizeof(html) - 200; i++) {
            pos += snprintf(html + pos, sizeof(html) - (size_t)pos, "<a href=\"%s\">%s</a> &nbsp; ", g_routes[i].path, g_routes[i].path);
        }
        pos += snprintf(html + pos, sizeof(html) - (size_t)pos, "</p>");
    }

    if (g_upload.enabled) {
        pos += snprintf(
            html + pos, sizeof(html) - (size_t)pos,
            "<hr><p><b>تست آپلود و تبدیل خودکار به WebP (کیفیت %d%%):</b></p>"
            "<input type=\"file\" id=\"f\" accept=\"image/*\">"
            "<button onclick=\"up()\">آپلود و پردازش تصویر</button><div id=\"res\"></div>"
            "<script>async function up(){const f=document.getElementById('f').files[0];if(!f)return;"
            "const fd=new FormData();fd.append('file',f);"
            "const r=await fetch('%s',{method:'POST',body:fd});const d=await r.json();"
            "const b=document.getElementById('res');b.style.display='block';"
            "b.innerHTML='<b>'+d.message+'</b><br>فایل نهایی: '+d.file+'<br>حجم قبلی: '+d.original_bytes+' بایت | حجم جدید: '+d.final_bytes+' بایت'"
            "+(d.url?'<br><img src=\"'+d.url+'\">':'');}</script>",
            g_upload.quality, g_upload.path
        );
    }

    pos += snprintf(html + pos, sizeof(html) - (size_t)pos, "</div></body></html>");
    send_http(fd, 200, "OK", "text/html; charset=utf-8", html, (size_t)pos);
}

static void handle_upload(int fd, const char *req_hdr, const char *body, size_t body_len) {
    const char *bp = NULL;
    const char *p = req_hdr;
    while (*p) {
        if (ci_starts(p, "boundary=")) {
            bp = p + 9;
            break;
        }
        p++;
    }
    if (!bp) {
        const char *err = "{\"ok\":false,\"message\":\"مرز فایل (boundary) یافت نشد.\"}";
        send_http(fd, 400, "Bad Request", "application/json; charset=utf-8", err, strlen(err));
        return;
    }

    char boundary[200];
    size_t bi = 0;
    if (*bp == '"') bp++;
    while (*bp && *bp != '\r' && *bp != '\n' && *bp != ';' && *bp != '"' && bi + 1 < sizeof(boundary)) {
        boundary[bi++] = *bp++;
    }
    boundary[bi] = '\0';

    const char *fn_pos = mem_find(body, body_len, "filename=\"", 10);
    if (!fn_pos) {
        const char *err = "{\"ok\":false,\"message\":\"فایلی برای آپلود ارسال نشده است.\"}";
        send_http(fd, 400, "Bad Request", "application/json; charset=utf-8", err, strlen(err));
        return;
    }
    fn_pos += 10;
    const char *fn_end = mem_find(fn_pos, (size_t)(body + body_len - fn_pos), "\"", 1);
    if (!fn_end) {
        const char *err = "{\"ok\":false,\"message\":\"نام فایل نامعتبر است.\"}";
        send_http(fd, 400, "Bad Request", "application/json; charset=utf-8", err, strlen(err));
        return;
    }

    char raw_fn[180];
    size_t fn_len = (size_t)(fn_end - fn_pos);
    if (fn_len >= sizeof(raw_fn)) fn_len = sizeof(raw_fn) - 1;
    memcpy(raw_fn, fn_pos, fn_len);
    raw_fn[fn_len] = '\0';

    const char *data_start = mem_find(fn_end, (size_t)(body + body_len - fn_end), "\r\n\r\n", 4);
    if (!data_start) {
        const char *err = "{\"ok\":false,\"message\":\"بدنه فایل ناقص است.\"}";
        send_http(fd, 400, "Bad Request", "application/json; charset=utf-8", err, strlen(err));
        return;
    }
    data_start += 4;

    char end_marker[220];
    snprintf(end_marker, sizeof(end_marker), "\r\n--%s", boundary);
    const char *data_end = mem_find(data_start, (size_t)(body + body_len - data_start), end_marker, strlen(end_marker));
    if (!data_end) data_end = body + body_len;
    size_t orig_size = (size_t)(data_end - data_start);

    char safe_base[120];
    char ext[24] = "bin";
    const char *dot = strrchr(raw_fn, '.');
    size_t base_limit = dot ? (size_t)(dot - raw_fn) : strlen(raw_fn);
    size_t si = 0;
    for (size_t k = 0; k < base_limit && si + 1 < sizeof(safe_base); k++) {
        unsigned char ch = (unsigned char)raw_fn[k];
        if (isalnum(ch) || ch == '_' || ch == '-') safe_base[si++] = (char)ch;
    }
    safe_base[si] = '\0';
    if (si == 0) snprintf(safe_base, sizeof(safe_base), "img_%ld", (long)time(NULL));
    if (dot && *(dot + 1)) {
        size_t ei = 0;
        for (const char *q = dot + 1; *q && ei + 1 < sizeof(ext); q++) {
            if (isalnum((unsigned char)*q)) ext[ei++] = (char)tolower((unsigned char)*q);
        }
        ext[ei] = '\0';
    }

    mkdir("uploads", 0755);
    char in_name[180], in_path[220];
    snprintf(in_name, sizeof(in_name), "%s.%s", safe_base, ext);
    snprintf(in_path, sizeof(in_path), "uploads/%s", in_name);

    FILE *fp = fopen(in_path, "wb");
    if (!fp) {
        const char *err = "{\"ok\":false,\"message\":\"خطا در ذخیره فایل روی سرور.\"}";
        send_http(fd, 500, "Internal Server Error", "application/json; charset=utf-8", err, strlen(err));
        return;
    }
    fwrite(data_start, 1, orig_size, fp);
    fclose(fp);

    char final_name[180], final_path[220];
    strcpy(final_name, in_name);
    strcpy(final_path, in_path);
    int converted = 0;

    int is_webp = (strcmp(ext, "webp") == 0);
    if (g_upload.convert_webp && (!g_upload.only_if_not_webp || !is_webp)) {
        snprintf(final_name, sizeof(final_name), "%s.webp", safe_base);
        snprintf(final_path, sizeof(final_path), "uploads/%s", final_name);
        char qbuf[16];
        snprintf(qbuf, sizeof(qbuf), "%d", g_upload.quality);
        pid_t pid = fork();
        if (pid == 0) {
            execlp("cwebp", "cwebp", "-quiet", "-q", qbuf, in_path, "-o", final_path, (char *)NULL);
            _exit(127);
        }
        int status = 0;
        if (pid > 0) waitpid(pid, &status, 0);
        if (pid > 0 && WIFEXITED(status) && WEXITSTATUS(status) == 0) {
            converted = 1;
            if (g_upload.replace_orig && strcmp(in_path, final_path) != 0) {
                unlink(in_path);
            }
        } else {
            strcpy(final_name, in_name);
            strcpy(final_path, in_path);
        }
    }

    struct stat st;
    size_t final_size = orig_size;
    if (stat(final_path, &st) == 0) final_size = (size_t)st.st_size;

    char json[1024];
    int jlen = snprintf(
        json, sizeof(json),
        "{\"ok\":true,\"converted\":%s,\"message\":\"%s\",\"file\":\"%s\",\"original_bytes\":%zu,\"final_bytes\":%zu,\"url\":\"/uploads/%s\"}",
        converted ? "true" : "false",
        g_upload.resp_text,
        final_name, orig_size, final_size, final_name
    );
    send_http(fd, 200, "OK", "application/json; charset=utf-8", json, (size_t)jlen);
}

static void handle_client(int fd) {
    size_t cap = 16384;
    char *buf = (char *)malloc(cap);
    if (!buf) return;
    size_t total = 0;
    const char *hdr_end = NULL;

    while (total < cap - 1) {
        ssize_t n = recv(fd, buf + total, cap - 1 - total, 0);
        if (n <= 0) break;
        total += (size_t)n;
        buf[total] = '\0';
        hdr_end = mem_find(buf, total, "\r\n\r\n", 4);
        if (hdr_end) break;
    }
    if (!hdr_end) {
        free(buf);
        return;
    }

    size_t hdr_len = (size_t)(hdr_end - buf);
    char *hdr = (char *)malloc(hdr_len + 1);
    memcpy(hdr, buf, hdr_len);
    hdr[hdr_len] = '\0';

    char method[16] = {0}, raw_path[512] = {0};
    sscanf(hdr, "%15s %511s", method, raw_path);
    char *qmark = strchr(raw_path, '?');
    if (qmark) *qmark = '\0';
    char path[512];
    url_decode(raw_path, path, sizeof(path));

    size_t content_len = 0;
    const char *hp = hdr;
    while (*hp) {
        if (ci_starts(hp, "Content-Length:")) {
            content_len = (size_t)strtoul(hp + 15, NULL, 10);
            break;
        }
        hp = strchr(hp, '\n');
        if (!hp) break;
        hp++;
    }
    if (content_len > MAX_UPLOAD_BYTES) content_len = MAX_UPLOAD_BYTES;

    size_t already = total - (hdr_len + 4);
    char *body = NULL;
    if (content_len > 0) {
        body = (char *)malloc(content_len + 1);
        if (body) {
            size_t copy_n = already > content_len ? content_len : already;
            memcpy(body, hdr_end + 4, copy_n);
            size_t have = copy_n;
            while (have < content_len) {
                ssize_t n = recv(fd, body + have, content_len - have, 0);
                if (n <= 0) break;
                have += (size_t)n;
            }
            body[have] = '\0';
            content_len = have;
        }
    }

    if (strcmp(method, "POST") == 0 && g_upload.enabled && strcmp(path, g_upload.path) == 0) {
        handle_upload(fd, hdr, body ? body : "", content_len);
    } else if (strcmp(method, "GET") == 0 && strcmp(path, "/") == 0) {
        send_dashboard(fd);
    } else if (strcmp(method, "GET") == 0 && strncmp(path, "/uploads/", 9) == 0) {
        const char *fname = path + 9;
        if (strstr(fname, "..") || strchr(fname, '/') || strchr(fname, '\\')) {
            send_http(fd, 403, "Forbidden", "text/plain", "Forbidden", 9);
        } else {
            char fpath[540];
            snprintf(fpath, sizeof(fpath), "uploads/%s", fname);
            FILE *fp = fopen(fpath, "rb");
            if (!fp) {
                send_http(fd, 404, "Not Found", "text/plain; charset=utf-8", "فایل پیدا نشد", strlen("فایل پیدا نشد"));
            } else {
                fseek(fp, 0, SEEK_END);
                long sz = ftell(fp);
                fseek(fp, 0, SEEK_SET);
                char *fbuf = (char *)malloc((size_t)sz);
                if (fbuf) {
                    fread(fbuf, 1, (size_t)sz, fp);
                    const char *ct = ends_with_ci(fname, ".webp") ? "image/webp"
                                   : ends_with_ci(fname, ".png") ? "image/png"
                                   : "image/jpeg";
                    send_http(fd, 200, "OK", ct, fbuf, (size_t)sz);
                    free(fbuf);
                }
                fclose(fp);
            }
        }
    } else {
        int matched = 0;
        for (int i = 0; i < g_route_count; i++) {
            if (strcmp(path, g_routes[i].path) == 0) {
                const char *ct = g_routes[i].is_json ? "application/json; charset=utf-8" : "text/plain; charset=utf-8";
                send_http(fd, 200, "OK", ct, g_routes[i].body, strlen(g_routes[i].body));
                matched = 1;
                break;
            }
        }
        if (!matched) {
            const char *nf = "مسیر مورد نظر در سرور هادی پیدا نشد.";
            send_http(fd, 404, "Not Found", "text/plain; charset=utf-8", nf, strlen(nf));
        }
    }

    free(body);
    free(hdr);
    free(buf);
}

int hadi_srv_start(void) {
    signal(SIGPIPE, SIG_IGN);
    signal(SIGINT, on_sigint);
    signal(SIGTERM, on_sigint);

    g_server_fd = socket(AF_INET, SOCK_STREAM, 0);
    if (g_server_fd < 0) {
        perror("socket");
        return 1;
    }
    int opt = 1;
    setsockopt(g_server_fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons((uint16_t)g_port);

    if (bind(g_server_fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("bind");
        close(g_server_fd);
        return 1;
    }
    if (listen(g_server_fd, 64) < 0) {
        perror("listen");
        close(g_server_fd);
        return 1;
    }

    printf("سرور بومی هادی (LLVM Native) روی http://localhost:%d روشن شد.\n", g_port);
    fflush(stdout);

    while (g_running) {
        int cfd = accept(g_server_fd, NULL, NULL);
        if (cfd < 0) continue;
        handle_client(cfd);
        close(cfd);
    }

    printf("\nسرور بومی هادی با موفقیت متوقف شد.\n");
    return 0;
}
