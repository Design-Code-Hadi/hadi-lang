import os, io, json, contextlib
from urllib.parse import urlparse, parse_qs, unquote
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from hadi_lang.frontend.parser import parse_file, HadiSyntaxError
from hadi_lang.runtime.interpreter import run_program
from hadi_lang.backends.llvm_gen import build_native, build_wasm, build_server_native
from hadi_lang.backends.web_gen import build_web, render_body, render_full_page
from hadi_lang.backends.server_gen import build_shared_host
from hadi_lang.studio.sync import program_to_visual_model, apply_visual_action

class _ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True

STUDIO_HTML = r"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>استودیوی زبان برنامه‌نویسی هادی (Hadi Studio)</title>
  <style>
    :root {
      --bg: #0f172a; --panel: #1e293b; --panel-2: #162032; --border: #334155;
      --text: #f1f5f9; --muted: #94a3b8; --accent: #22c55e; --blue: #3b82f6; --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body { margin:0; font-family:Tahoma, system-ui, sans-serif; background:var(--bg); color:var(--text); height:100dvh; display:flex; flex-direction:column; overflow:hidden; }
    header { background:var(--panel); border-bottom:1px solid var(--border); padding:10px 12px; display:flex; flex-wrap:wrap; align-items:center; gap:8px; justify-content:space-between; }
    .brand { display:flex; align-items:center; gap:8px; font-weight:bold; font-size:0.95rem; }
    .pill { background:#064e3b; color:#6ee7b7; padding:3px 9px; border-radius:99px; font-size:0.75rem; }
    .controls { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
    select, button, input { font-family:inherit; border-radius:8px; border:1px solid var(--border); background:#0b1220; color:var(--text); padding:7px 10px; font-size:0.84rem; }
    button { cursor:pointer; background:#1e293b; transition:opacity .15s; }
    button:hover { opacity:0.9; }
    .btn-green { background:#16a34a; border-color:#16a34a; color:#fff; }
    .btn-blue { background:#2563eb; border-color:#2563eb; color:#fff; }
    .btn-red { background:#dc2626; border-color:#dc2626; color:#fff; }
    .mobile-tabs { display:none; background:#111c30; border-bottom:1px solid var(--border); padding:6px; gap:6px; }
    .mobile-tabs button { flex:1; padding:9px 6px; font-size:0.83rem; }
    .mobile-tabs button.active { background:var(--blue); border-color:var(--blue); color:#fff; }
    main { flex:1; display:flex; min-height:0; overflow:hidden; }
    .pane { flex:1; display:flex; flex-direction:column; min-width:0; min-height:0; }
    .code-pane { border-left:1px solid var(--border); background:var(--panel-2); }
    .snippets { display:flex; flex-wrap:wrap; gap:5px; padding:8px; background:#0f1a2d; border-bottom:1px solid var(--border); }
    .snippets button { padding:5px 8px; font-size:0.76rem; background:#1e293b; }
    textarea#editor {
      flex:1; width:100%; border:none; outline:none; resize:none; padding:14px;
      background:#0b1220; color:#e2e8f0; font-family:Tahoma, 'Vazirmatn', monospace;
      font-size:0.96rem; line-height:1.9; direction:rtl; unicode-bidi:plaintext; tab-size:4;
    }
    .status-bar { padding:7px 12px; font-size:0.78rem; background:#0f172a; border-top:1px solid var(--border); display:flex; justify-content:space-between; align-items:center; gap:8px; }
    .status-ok { color:#4ade80; }
    .status-err { color:#f87171; white-space:pre-wrap; }
    .visual-pane { background:#e2e8f0; position:relative; }
    .visual-bar { background:var(--panel); color:var(--text); padding:8px 10px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px; font-size:0.8rem; }
    .mode-group { display:flex; gap:4px; }
    .mode-group button.active { background:var(--blue); border-color:var(--blue); color:#fff; }
    iframe#preview { flex:1; width:100%; border:none; background:#f1f5f9; }
    .inspector { background:#111c30; color:var(--text); border-top:2px solid var(--blue); padding:10px 12px; max-height:46%; overflow-y:auto; display:none; }
    .inspector.open { display:block; }
    .insp-head { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; font-weight:bold; font-size:0.88rem; }
    .live-badge { font-size:0.72rem; color:#4ade80; font-weight:normal; margin-right:8px; }
    .insp-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:8px; }
    .field { display:flex; flex-direction:column; gap:4px; font-size:0.78rem; color:var(--muted); }
    .field input, .field select { width:100%; }
    .swatches { display:flex; flex-wrap:wrap; gap:5px; margin-top:4px; }
    .swatch { width:24px; height:24px; border-radius:6px; border:2px solid #475569; cursor:pointer; padding:0; }
    .insp-actions { display:flex; flex-wrap:wrap; gap:6px; margin-top:10px; align-items:center; justify-content:space-between; }
    .console-box { background:#020617; color:#cbd5e1; border-top:1px solid var(--border); padding:10px 12px; font-size:0.82rem; max-height:170px; overflow-y:auto; white-space:pre-wrap; display:none; }
    .console-box.open { display:block; }
    @media (max-width: 860px) {
      .mobile-tabs { display:flex; }
      .pane { display:none; }
      .pane.mob-active { display:flex; }
      .code-pane { border-left:none; }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span>استودیوی زبان هادی</span>
      <span class="pill">v0.7.3 زنده و آنی</span>
    </div>
    <div class="controls">
      <select id="fileSelect" onchange="loadFile(this.value)"></select>
      <button onclick="createNewFile()">+ فایل جدید</button>
      <button class="btn-blue" onclick="runAction('run')">اجرا / تست</button>
      <select id="buildTarget" onchange="if(this.value){runAction(this.value);this.value='';}">
        <option value="">ساخت خروجی...</option>
        <option value="build_web">وب + WebAssembly</option>
        <option value="build_native">فایل اجرایی LLVM</option>
        <option value="build_vps">سرور VPS (LLVM)</option>
        <option value="build_shared">هاست اشتراکی (PHP)</option>
      </select>
    </div>
  </header>

  <div class="mobile-tabs">
    <button id="tabCode" class="active" onclick="switchTab('code')">کد فارسی (.Hadi)</button>
    <button id="tabVisual" onclick="switchTab('visual')">پیش‌نمایش و ویرایش بصری</button>
  </div>

  <main>
    <section id="paneCode" class="pane code-pane mob-active">
      <div class="snippets">
        <button onclick="insertSnippet('section')">+ بخش</button>
        <button onclick="insertSnippet('h2')">+ تیتر</button>
        <button onclick="insertSnippet('p')">+ پاراگراف</button>
        <button onclick="insertSnippet('btn')">+ دکمه</button>
        <button onclick="insertSnippet('img')">+ تصویر</button>
        <button onclick="insertSnippet('divider')">+ خط جداکننده</button>
        <button onclick="insertSnippet('state')">+ حالت</button>
        <button onclick="insertSnippet('click')">+ رویداد کلیک</button>
      </div>
      <textarea id="editor" spellcheck="false" placeholder="کد طبیعی فارسی .Hadi را اینجا بنویسید..."></textarea>
      <div id="consoleBox" class="console-box"></div>
      <div class="status-bar">
        <span id="statusText" class="status-ok">ذخیره و همگام‌سازی لحظه‌ای فعال است</span>
        <span id="summaryText" style="color:var(--muted);"></span>
      </div>
    </section>

    <section id="paneVisual" class="pane visual-pane">
      <div class="visual-bar">
        <div class="mode-group">
          <button id="btnModeEdit" class="active" onclick="setEditMode(true)">حالت ویرایش بصری</button>
          <button id="btnModeTest" onclick="setEditMode(false)">تست کلیک (WASM)</button>
        </div>
        <div class="mode-group">
          <button onclick="visualAddSection()">+ بخش جدید</button>
          <button onclick="openQuickAdd()">+ عنصر جدید</button>
        </div>
      </div>
      <iframe id="preview"></iframe>
      <div id="inspector" class="inspector"></div>
    </section>
  </main>

  <script>
    const PERSIAN_COLORS = [
      { fa: 'سفید', hex: '#ffffff' }, { fa: 'خاکستری', hex: '#e5e7eb' },
      { fa: 'آبی', hex: '#2563eb' }, { fa: 'سبز', hex: '#16a34a' },
      { fa: 'قرمز', hex: '#dc2626' }, { fa: 'زرد', hex: '#eab308' },
      { fa: 'نارنجی', hex: '#f97316' }, { fa: 'بنفش', hex: '#7c3aed' },
      { fa: 'صورتی', hex: '#ec4899' }, { fa: 'سیاه', hex: '#111111' }
    ];

    let currentFile = '';
    let visualModel = null;
    let editMode = true;
    let previewReady = false;
    let lastSelected = null;

    let codeTimer = null;
    let codeBusy = false;
    let codePending = false;

    let visualTimer = null;
    let visualBusy = false;
    let visualPending = null;

    const editor = document.getElementById('editor');
    const preview = document.getElementById('preview');
    const inspector = document.getElementById('inspector');
    const statusText = document.getElementById('statusText');
    const summaryText = document.getElementById('summaryText');
    const consoleBox = document.getElementById('consoleBox');

    function setStatus(msg, isErr) {
      statusText.textContent = msg;
      statusText.className = isErr ? 'status-err' : 'status-ok';
    }

    function showConsole(text) {
      consoleBox.textContent = text;
      consoleBox.classList.add('open');
    }

    function switchTab(tab) {
      document.getElementById('paneCode').classList.toggle('mob-active', tab === 'code');
      document.getElementById('paneVisual').classList.toggle('mob-active', tab === 'visual');
      document.getElementById('tabCode').classList.toggle('active', tab === 'code');
      document.getElementById('tabVisual').classList.toggle('active', tab === 'visual');
    }

    function setEditMode(enabled) {
      editMode = enabled;
      document.getElementById('btnModeEdit').classList.toggle('active', enabled);
      document.getElementById('btnModeTest').classList.toggle('active', !enabled);
      if (!enabled) inspector.classList.remove('open');
      if (preview.contentWindow) {
        preview.contentWindow.postMessage({ type: 'hadi-set-edit-mode', enabled }, '*');
      }
    }

    function reloadPreview(ver) {
      if (!currentFile) return;
      previewReady = false;
      preview.src = '/studio/preview?file=' + encodeURIComponent(currentFile) + '&edit=' + (editMode ? '1' : '0') + '&v=' + encodeURIComponent(ver || Date.now());
    }

    function patchOrReloadPreview(data) {
      if (previewReady && data.has_web && preview.contentWindow) {
        preview.contentWindow.postMessage({
          type: 'hadi-patch',
          title: data.title,
          html: data.html,
          states: data.states,
          strings: data.strings,
          has_wasm: data.has_wasm,
          wasm_changed: data.wasm_changed,
          wasm_url: data.wasm_url,
          selected: lastSelected
        }, '*');
      } else {
        reloadPreview(data.version);
      }
    }

    async function refreshFileList(selectName) {
      const res = await fetch('/api/files');
      const data = await res.json();
      const sel = document.getElementById('fileSelect');
      sel.innerHTML = '';
      data.files.forEach(fn => {
        const opt = document.createElement('option');
        opt.value = fn;
        opt.textContent = fn;
        sel.appendChild(opt);
      });
      const target = selectName || data.default || data.files[0];
      if (target) {
        sel.value = target;
        await loadFile(target);
      }
    }

    async function loadFile(name) {
      currentFile = name;
      lastSelected = null;
      inspector.classList.remove('open');
      consoleBox.classList.remove('open');
      const res = await fetch('/api/file?name=' + encodeURIComponent(name));
      const data = await res.json();
      editor.value = data.content || '';
      visualModel = data.visual_model || null;
      summaryText.textContent = data.summary || '';
      if (data.ok) {
        setStatus('ذخیره لحظه‌ای آماده است (' + name + ')', false);
      } else {
        setStatus(data.error || 'خطا در تحلیل فایل', true);
      }
      reloadPreview(data.version);
    }

    async function saveCodeNow() {
      if (!currentFile) return;
      if (codeBusy) { codePending = true; return; }
      codeBusy = true;
      codePending = false;
      try {
        const res = await fetch('/api/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ file: currentFile, content: editor.value })
        });
        const data = await res.json();
        summaryText.textContent = data.summary || '';
        if (data.ok) {
          visualModel = data.visual_model;
          setStatus('در لحظه ذخیره و اعمال شد', false);
          patchOrReloadPreview(data);
        } else {
          setStatus(data.error, true);
        }
      } finally {
        codeBusy = false;
        if (codePending) saveCodeNow();
      }
    }

    editor.addEventListener('input', () => {
      clearTimeout(codeTimer);
      codeTimer = setTimeout(saveCodeNow, 150);
    });

    editor.addEventListener('keydown', (e) => {
      if (e.key === 'Tab') {
        e.preventDefault();
        const s = editor.selectionStart, end = editor.selectionEnd;
        editor.value = editor.value.substring(0, s) + '    ' + editor.value.substring(end);
        editor.selectionStart = editor.selectionEnd = s + 4;
        clearTimeout(codeTimer);
        codeTimer = setTimeout(saveCodeNow, 120);
      }
    });

    function insertSnippet(kind) {
      const map = {
        section: '\n    یک بخش با ابعاد ۶۰۰ در ۴۰۰ پیکسل و بک گراند سفید بساز:\n        یک تیتر در سمت راست بنویس:\n            عنوان بخش جدید\n',
        h2: '\n        یک تیتر در سمت چپ بنویس:\n            تیتر جدید\n',
        p: '\n        یک پاراگراف در سمت چپ بنویس:\n            متن جدید در زبان هادی.\n',
        btn: '\n        یک دکمه آبی در سمت چپ بساز و رویش بنویس «کلیک کن».\n',
        img: '\n        تصویر ./hp.webp را با ابعاد ۴۰۰ در ۴۰۰ در سمت راست قرار بده.\n',
        divider: '\n        یک خط مشکی جداکننده در سمت چپ قرار بده.\n',
        state: '\n    حالت شمارنده برابر ۰ باشد.\n',
        click: '\n    اگر روی دکمه «کلیک کن» کلیک شد:\n        بنویس «دکمه با موفقیت کلیک شد!».\n'
      };
      const snip = map[kind] || '';
      const pos = editor.selectionStart || editor.value.length;
      editor.value = editor.value.slice(0, pos) + snip + editor.value.slice(pos);
      editor.focus();
      saveCodeNow();
    }

    async function createNewFile() {
      const raw = prompt('نام فایل جدید را به فارسی یا انگلیسی بنویسید (مثال: محصول):');
      if (!raw) return;
      const res = await fetch('/api/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: raw })
      });
      const data = await res.json();
      if (data.ok) {
        await refreshFileList(data.file);
      } else {
        alert(data.error || 'خطا در ساخت فایل');
      }
    }

    async function runAction(mode) {
      if (!currentFile) return;
      await saveCodeNow();
      showConsole('در حال اجرا...');
      const res = await fetch('/api/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file: currentFile, mode })
      });
      const data = await res.json();
      showConsole(data.output || (data.ok ? 'انجام شد.' : data.error));
      if (window.innerWidth <= 860) switchTab('code');
    }

    async function sendVisualEdit(action, payload, afterCb) {
      if (visualBusy) {
        visualPending = { action, payload, afterCb };
        return;
      }
      visualBusy = true;
      visualPending = null;
      try {
        const res = await fetch('/api/visual_edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ file: currentFile, action, payload })
        });
        const data = await res.json();
        if (data.ok) {
          editor.value = data.content;
          visualModel = data.visual_model;
          if (afterCb) afterCb(data);
          setStatus('تغییر بصری در لحظه در کد فارسی ثبت شد', false);
          patchOrReloadPreview(data);
        } else {
          setStatus(data.error || 'خطا در همگام‌سازی بصری', true);
        }
      } finally {
        visualBusy = false;
        if (visualPending) {
          const nxt = visualPending;
          visualPending = null;
          sendVisualEdit(nxt.action, nxt.payload, nxt.afterCb);
        }
      }
    }

    function queueVisual(fn, delay) {
      clearTimeout(visualTimer);
      visualTimer = setTimeout(fn, delay || 80);
    }

    function visualAddSection() {
      sendVisualEdit('add_section', { w: 720, h: 320, bg: '#ffffff' });
    }

    function openQuickAdd() {
      const secCount = visualModel ? visualModel.sections.length : 0;
      let secOpts = '';
      for (let i = 0; i < Math.max(1, secCount); i++) {
        secOpts += '<option value="' + i + '">بخش ' + (i + 1) + '</option>';
      }
      inspector.innerHTML =
        '<div class="insp-head"><span>افزودن عنصر بصری جدید</span>' +
        '<button onclick="inspector.classList.remove(\'open\')">بستن</button></div>' +
        '<div class="insp-grid">' +
        '<div class="field"><label>نوع عنصر</label><select id="qaKind">' +
        '<option value="h2">تیتر</option><option value="p">پاراگراف</option>' +
        '<option value="button">دکمه</option><option value="img">تصویر</option><option value="divider">خط جداکننده</option></select></div>' +
        '<div class="field"><label>ستون</label><select id="qaCol">' +
        '<option value="right">سمت راست</option><option value="center">وسط</option><option value="left" selected>سمت چپ</option></select></div>' +
        '<div class="field"><label>در کدام بخش؟</label><select id="qaSec">' + secOpts + '</select></div>' +
        '</div><div class="insp-actions">' +
        '<button class="btn-green" onclick="doQuickAdd()">افزودن فوری</button></div>';
      inspector.classList.add('open');
    }

    function doQuickAdd() {
      sendVisualEdit('add_item', {
        kind: document.getElementById('qaKind').value,
        col: document.getElementById('qaCol').value,
        sec: Number(document.getElementById('qaSec').value)
      });
      inspector.classList.remove('open');
    }

    function pickColor(inputId, hex, triggerName, arg) {
      const inp = document.getElementById(inputId);
      if (inp) inp.value = hex;
      if (triggerName === 'sec') liveSection(arg);
      if (triggerName === 'item') liveItem();
    }

    function swatchButtons(inputId, triggerName, arg) {
      return '<div class="swatches">' + PERSIAN_COLORS.map(c =>
        '<button type="button" class="swatch" title="' + c.fa + '" style="background:' + c.hex + '" ' +
        'onclick="pickColor(\'' + inputId + '\',\'' + c.hex + '\',\'' + triggerName + '\',' + (arg === undefined ? 'null' : arg) + ')"></button>'
      ).join('') + '</div>';
    }

    function escAttr(s) {
      return String(s || '').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;');
    }

    function openInspector(sel) {
      if (!visualModel) return;
      lastSelected = sel;

      if (sel.el === 'title') {
        inspector.innerHTML =
          '<div class="insp-head"><div>ویرایش عنوان اصلی <span class="live-badge">● تغییر لحظه‌ای فعال</span></div>' +
          '<button onclick="inspector.classList.remove(\'open\')">بستن</button></div>' +
          '<div class="field"><label>متن عنوان (هم‌زمان در صفحه و کد فارسی تغییر می‌کند)</label>' +
          '<input id="fTitle" value="' + escAttr(visualModel.page_title) + '" oninput="queueVisual(liveTitle, 70)"></div>';
        inspector.classList.add('open');
        return;
      }

      if (sel.el === 'section') {
        const sec = visualModel.sections[sel.sec];
        if (!sec) return;
        if (sec.kind === 'divider') {
          inspector.innerHTML =
            '<div class="insp-head"><div>ویرایش خط جداکننده تمام‌عرض <span class="live-badge">● تغییر لحظه‌ای فعال</span></div>' +
            '<button onclick="inspector.classList.remove(\'open\')">بستن</button></div>' +
            '<div class="insp-grid">' +
            '<div class="field"><label>عرض خط (پیکسل)</label><input id="fW" type="number" value="' + sec.w + '" oninput="queueVisual(() => liveSection(' + sel.sec + ', true), 80)"></div>' +
            '<div class="field"><label>ضخامت خط (پیکسل)</label><input id="fH" type="number" min="1" max="20" value="' + (sec.h || 2) + '" oninput="queueVisual(() => liveSection(' + sel.sec + ', true), 60)"></div>' +
            '<div class="field"><label>رنگ خط</label><input id="fBg" type="color" value="' + escAttr(sec.bg) + '" oninput="queueVisual(() => liveSection(' + sel.sec + ', true), 50)">' + swatchButtons('fBg', 'sec', sel.sec) + '</div>' +
            '</div><div class="insp-actions"><span class="live-badge">بدون نیاز به دکمه ذخیره</span>' +
            '<button class="btn-red" onclick="deleteSection(' + sel.sec + ')">حذف خط</button></div>';
          inspector.classList.add('open');
          return;
        }
        inspector.innerHTML =
          '<div class="insp-head"><div>ویرایش بخش ' + (sel.sec + 1) + ' <span class="live-badge">● تغییر لحظه‌ای فعال</span></div>' +
          '<button onclick="inspector.classList.remove(\'open\')">بستن</button></div>' +
          '<div class="insp-grid">' +
          '<div class="field"><label>عرض (پیکسل)</label><input id="fW" type="number" value="' + sec.w + '" oninput="queueVisual(() => liveSection(' + sel.sec + ', false), 80)"></div>' +
          '<div class="field"><label>ارتفاع (۰ = خودکار)</label><input id="fH" type="number" min="0" value="' + sec.h + '" oninput="queueVisual(() => liveSection(' + sel.sec + ', false), 80)"></div>' +
          '<div class="field"><label>رنگ پس‌زمینه (بک گراند)</label><input id="fBg" type="color" value="' + escAttr(sec.bg) + '" oninput="queueVisual(() => liveSection(' + sel.sec + ', false), 50)">' + swatchButtons('fBg', 'sec', sel.sec) + '</div>' +
          '</div><div class="insp-actions"><span class="live-badge">بدون نیاز به دکمه ذخیره</span>' +
          '<button class="btn-red" onclick="deleteSection(' + sel.sec + ')">حذف بخش</button></div>';
        inspector.classList.add('open');
        return;
      }

            if (sel.el === 'item') {
        const sec = visualModel.sections[sel.sec];
        if (!sec || !sec[sel.col] || !sec[sel.col][sel.idx]) return;
        const item = sec[sel.col][sel.idx];
        const kindFa = { h2: 'تیتر', p: 'پاراگراف', button: 'دکمه', img: 'تصویر', divider: 'خط جداکننده' }[item.kind] || 'عنصر';

        let fields = '';
        if (item.kind === 'img') {
          fields += '<div class="field"><label>مسیر تصویر</label><input id="fSrc" dir="ltr" value="' + escAttr(item.src) + '" oninput="queueVisual(liveItem, 100)"></div>';
          fields += '<div class="field"><label>عرض</label><input id="fIW" type="number" value="' + item.w + '" oninput="queueVisual(liveItem, 80)"></div>';
          fields += '<div class="field"><label>ارتفاع</label><input id="fIH" type="number" value="' + item.h + '" oninput="queueVisual(liveItem, 80)"></div>';
        } else if (item.kind === 'divider') {
          fields += '<div class="field"><label>ضخامت خط (پیکسل)</label><input id="fThick" type="number" min="1" max="20" value="' + (item.h || 2) + '" oninput="queueVisual(liveItem, 60)"></div>';
          fields += '<div class="field"><label>رنگ خط</label><input id="fColor" type="color" value="' + escAttr(item.color) + '" oninput="queueVisual(liveItem, 50)">' + swatchButtons('fColor', 'item') + '</div>';
        } else {
          fields += '<div class="field"><label>متن ' + kindFa + '</label><input id="fText" value="' + escAttr(item.text) + '" oninput="queueVisual(liveItem, 70)"></div>';
        }
        if (item.kind === 'button') {
          fields += '<div class="field"><label>رنگ دکمه</label><input id="fColor" type="color" value="' + escAttr(item.color) + '" oninput="queueVisual(liveItem, 50)">' + swatchButtons('fColor', 'item') + '</div>';
        }
        fields += '<div class="field"><label>مکان در بخش</label><select id="fCol" onchange="liveItem()">' +
          '<option value="right"' + (sel.col === 'right' ? ' selected' : '') + '>سمت راست</option>' +
          '<option value="center"' + (sel.col === 'center' ? ' selected' : '') + '>وسط</option>' +
          '<option value="left"' + (sel.col === 'left' ? ' selected' : '') + '>سمت چپ</option></select></div>';

        inspector.innerHTML =
          '<div class="insp-head"><div>ویرایش ' + kindFa + ' <span class="live-badge">● تغییر لحظه‌ای فعال</span></div>' +
          '<button onclick="inspector.classList.remove(\'open\')">بستن</button></div>' +
          '<div class="insp-grid">' + fields + '</div>' +
          '<div class="insp-actions"><span class="live-badge">تغییرات در لحظه داخل کد فارسی ثبت می‌شوند</span>' +
          '<button class="btn-red" onclick="deleteItem()">حذف ' + kindFa + '</button></div>';
        inspector.classList.add('open');
      }
    }

    function liveTitle() {
      const el = document.getElementById('fTitle');
      if (!el) return;
      sendVisualEdit('update_title', { title: el.value });
    }

    function liveSection(secIdx, isDivider) {
      const wEl = document.getElementById('fW');
      const hEl = document.getElementById('fH');
      const bgEl = document.getElementById('fBg');
      if (!wEl || !hEl || !bgEl) return;
      const w = Number(wEl.value), h = Number(hEl.value);
      if (w < 80) return;
      if (isDivider && (h < 1 || h > 20)) return;
      if (!isDivider && h < 0) return;
      sendVisualEdit('update_section', { sec: secIdx, w, h, bg: bgEl.value });
    }

        function deleteSection(secIdx) {
      if (!confirm('این بخش از صفحه و کد فارسی حذف شود؟')) return;
      lastSelected = null;
      inspector.classList.remove('open');
      sendVisualEdit('delete_section', { sec: secIdx });
    }

    function liveItem() {
      if (!lastSelected || lastSelected.el !== 'item') return;
      const prevCol = lastSelected.col;
      const colEl = document.getElementById('fCol');
      if (!colEl) return;
      const newCol = colEl.value;
      const payload = {
        sec: lastSelected.sec,
        col: prevCol,
        idx: lastSelected.idx,
        new_col: newCol
      };
      if (document.getElementById('fText')) payload.text = document.getElementById('fText').value;
      if (document.getElementById('fColor')) payload.color = document.getElementById('fColor').value;
      if (document.getElementById('fSrc')) payload.src = document.getElementById('fSrc').value;
      if (document.getElementById('fIW')) {
        const iw = Number(document.getElementById('fIW').value);
        if (iw >= 32) payload.w = iw;
      }
      if (document.getElementById('fIH')) {
        const ih = Number(document.getElementById('fIH').value);
        if (ih >= 32) payload.h = ih;
      }
      if (document.getElementById('fThick')) {
        const th = Number(document.getElementById('fThick').value);
        if (th >= 1 && th <= 20) payload.h = th;
      }
      sendVisualEdit('update_item', payload, (data) => {
        if (newCol !== prevCol && data.visual_model && data.visual_model.sections[lastSelected.sec]) {
          lastSelected.col = newCol;
          lastSelected.idx = Math.max(0, data.visual_model.sections[lastSelected.sec][newCol].length - 1);
        }
      });
    }

    function deleteItem() {
      if (!lastSelected) return;
      const target = { sec: lastSelected.sec, col: lastSelected.col, idx: lastSelected.idx };
      lastSelected = null;
      inspector.classList.remove('open');
      sendVisualEdit('delete_item', target);
    }

    window.addEventListener('message', (e) => {
      if (!e.data) return;
      if (e.data.type === 'hadi-ready') previewReady = true;
      if (e.data.type === 'hadi-select') openInspector(e.data);
    });

    refreshFileList();
  </script>
</body>
</html>
"""

def _list_hadi_files(root_dir: str):
    files = []
    for name in sorted(os.listdir(root_dir)):
        if name.lower().endswith(".hadi") and os.path.isfile(os.path.join(root_dir, name)):
            if name != "پروژه.Hadi":
                files.append(name)
    return files

def _safe_file_path(root_dir: str, name: str):
    base = os.path.basename(name or "")
    if not base.lower().endswith(".hadi"):
        raise ValueError("پسوند فایل باید .Hadi باشد.")
    return os.path.join(root_dir, base)

def _summary_of(prog):
    srv_r = len(prog.server.routes) if prog.server else 0
    return f"توابع: {len(prog.functions)} | حالت‌ها: {len(prog.web_states)} | بخش‌های وب: {len(prog.web_sections)} | سرور: {srv_r}"

def _wasm_signature(prog):
    return repr((prog.functions, prog.web_states, prog.web_events))

def serve_studio(root_dir: str = ".", default_file: str = None, port: int = 7000):
    root_dir = os.path.abspath(root_dir)
    build_dir = os.path.join(root_dir, "build")
    os.makedirs(build_dir, exist_ok=True)
    wasm_cache = {}

    def prepare_web_artifacts(fpath: str):
        prog = parse_file(fpath)
        has_wasm = bool(prog.web_states or prog.web_events)
        wasm_file = os.path.join(build_dir, "studio_app.wasm")
        prev = wasm_cache.get(fpath)

        if not has_wasm:
            wasm_cache[fpath] = {"prog": prog, "states": [], "strings": [], "wasm": None, "sig": None}
            return prog, [], [], False

        sig = _wasm_signature(prog)
        if prev and prev.get("sig") == sig and prev.get("wasm") and os.path.isfile(prev["wasm"]):
            prev["prog"] = prog
            return prog, prev["states"], prev["strings"], False

        _, _, states, strings = build_wasm(prog, wasm_file, work_dir=build_dir)
        wasm_cache[fpath] = {"prog": prog, "states": states, "strings": strings, "wasm": wasm_file, "sig": sig}
        return prog, states, strings, True

    def build_patch_payload(fpath: str, prog, states, strings, wasm_changed: bool, ver):
        name = os.path.basename(fpath)
        has_web = bool(prog.web_sections or prog.web_states)
        has_wasm = bool(prog.web_states or prog.web_events)
        return {
            "has_web": has_web,
            "title": prog.page_title,
            "html": render_body(prog, root_dir, studio_mode=True, asset_prefix="/assets/") if has_web else "",
            "states": states,
            "strings": strings,
            "has_wasm": has_wasm,
            "wasm_changed": wasm_changed,
            "wasm_url": f"/studio/wasm?file={name}&v={ver}" if has_wasm else "",
            "version": ver,
        }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, ctype, data: bytes):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, obj, code=200):
            self._send(code, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _read_json(self):
            clen = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(clen) if clen > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                self._send(200, "text/html; charset=utf-8", STUDIO_HTML.encode("utf-8"))
                return

            if path == "/api/files":
                files = _list_hadi_files(root_dir)
                chosen = os.path.basename(default_file) if default_file else None
                if chosen not in files:
                    chosen = "خانه.Hadi" if "خانه.Hadi" in files else (files[0] if files else "")
                self._send_json({"ok": True, "files": files, "default": chosen})
                return

            if path == "/api/file":
                try:
                    name = qs.get("name", [""])[0]
                    fpath = _safe_file_path(root_dir, name)
                    content = open(fpath, encoding="utf-8").read()
                    ver = os.path.getmtime(fpath)
                    try:
                        prog, _, _, _ = prepare_web_artifacts(fpath)
                        self._send_json({
                            "ok": True, "name": os.path.basename(fpath), "content": content,
                            "summary": _summary_of(prog), "visual_model": program_to_visual_model(prog),
                            "version": ver
                        })
                    except Exception as e:
                        self._send_json({"ok": False, "name": os.path.basename(fpath), "content": content, "error": str(e), "version": ver})
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)}, code=400)
                return

            if path == "/studio/preview":
                name = qs.get("file", [""])[0]
                edit_flag = qs.get("edit", ["1"])[0] == "1"
                try:
                    fpath = _safe_file_path(root_dir, name)
                    prog, states, strings, _ = prepare_web_artifacts(fpath)
                    if not prog.web_sections and not prog.web_states:
                        msg_html = (
                            '<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="UTF-8">'
                            '<style>body{font-family:Tahoma,sans-serif;background:#f1f5f9;color:#334155;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center;padding:20px}'
                            '.box{background:#fff;padding:24px;border-radius:16px;box-shadow:0 10px 24px rgba(0,0,0,.08);max-width:420px;line-height:1.9}</style></head>'
                            '<body><div class="box"><h3>این فایل فاقد «بخش وب:» است</h3>'
                            '<p>برای اجرای منطق یا سرور این فایل از دکمه <b>«اجرا / تست»</b> یا منوی <b>«ساخت خروجی»</b> استفاده کنید، یا روی <b>«+ بخش جدید»</b> بزنید.</p></div></body></html>'
                        )
                        self._send(200, "text/html; charset=utf-8", msg_html.encode("utf-8"))
                        return
                    ver = os.path.getmtime(fpath)
                    wasm_url = f"/studio/wasm?file={name}&v={ver}"
                    page = render_full_page(
                        prog, root_dir, states, strings, wasm_url,
                        dev_mode=False, studio_mode=True, studio_edit=edit_flag, asset_prefix="/assets/"
                    )
                    self._send(200, "text/html; charset=utf-8", page.encode("utf-8"))
                except Exception as e:
                    err_html = (
                        '<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="UTF-8"></head>'
                        f'<body style="font-family:Tahoma;padding:24px;background:#fef2f2;color:#991b1b;white-space:pre-wrap;">{e}</body></html>'
                    )
                    self._send(200, "text/html; charset=utf-8", err_html.encode("utf-8"))
                return

            if path == "/studio/wasm":
                name = qs.get("file", [""])[0]
                try:
                    fpath = _safe_file_path(root_dir, name)
                    info = wasm_cache.get(fpath)
                    if info and info.get("wasm") and os.path.isfile(info["wasm"]):
                        self._send(200, "application/wasm", open(info["wasm"], "rb").read())
                        return
                except Exception:
                    pass
                self._send(404, "text/plain", b"No WASM")
                return

            if path.startswith("/assets/"):
                rel = path[len("/assets/"):]
                cand = os.path.normpath(os.path.join(root_dir, rel))
                if cand.startswith(root_dir) and os.path.isfile(cand):
                    ct = "image/webp" if cand.endswith(".webp") else ("image/png" if cand.endswith(".png") else "application/octet-stream")
                    self._send(200, ct, open(cand, "rb").read())
                    return
                self._send(404, "text/plain", b"Not Found")
                return

            self._send(404, "text/plain; charset=utf-8", "مسیر یافت نشد".encode("utf-8"))

        def do_POST(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            try:
                data = self._read_json()
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=400)
                return

            if path == "/api/save":
                try:
                    fpath = _safe_file_path(root_dir, data.get("file", ""))
                    with open(fpath, "w", encoding="utf-8") as f:
                        f.write(data.get("content", ""))
                    ver = os.path.getmtime(fpath)
                    prog, states, strings, wasm_changed = prepare_web_artifacts(fpath)
                    resp = {
                        "ok": True,
                        "summary": _summary_of(prog),
                        "visual_model": program_to_visual_model(prog),
                    }
                    resp.update(build_patch_payload(fpath, prog, states, strings, wasm_changed, ver))
                    self._send_json(resp)
                except (HadiSyntaxError, RuntimeError, Exception) as e:
                    self._send_json({"ok": False, "error": str(e)})
                return

            if path == "/api/create":
                try:
                    raw_name = (data.get("name") or "").strip()
                    if not raw_name:
                        raise ValueError("نام فایل خالی است.")
                    if not raw_name.lower().endswith(".hadi"):
                        raw_name += ".Hadi"
                    fpath = _safe_file_path(root_dir, raw_name)
                    if not os.path.exists(fpath):
                        starter = (
                            "بخش وب:\n"
                            "    یک عنوان اصلی برای صفحه بساز:\n"
                            f"        صفحه {raw_name[:-5]}\n\n"
                            "    یک بخش با ابعاد ۷۰۰ در ۴۰۰ پیکسل و بک گراند سفید بساز:\n"
                            "        یک تیتر در سمت راست بنویس:\n"
                            "            خوش آمدید به زبان هادی\n"
                            "        یک پاراگراف در سمت راست بنویس:\n"
                            "            روی هر بخش کلیک کنید تا زنده و لحظه‌ای ویرایش شود.\n"
                        )
                        with open(fpath, "w", encoding="utf-8") as f:
                            f.write(starter)
                    self._send_json({"ok": True, "file": os.path.basename(fpath)})
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)})
                return

            if path == "/api/visual_edit":
                try:
                    fpath = _safe_file_path(root_dir, data.get("file", ""))
                    new_code, _ = apply_visual_action(fpath, data.get("action", ""), data.get("payload", {}))
                    prog, states, strings, wasm_changed = prepare_web_artifacts(fpath)
                    ver = os.path.getmtime(fpath)
                    resp = {
                        "ok": True,
                        "content": new_code,
                        "visual_model": program_to_visual_model(prog),
                    }
                    resp.update(build_patch_payload(fpath, prog, states, strings, wasm_changed, ver))
                    self._send_json(resp)
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)})
                return

            if path == "/api/run":
                try:
                    fpath = _safe_file_path(root_dir, data.get("file", ""))
                    mode = data.get("mode", "run")
                    prog = parse_file(fpath)
                    buf = io.StringIO()
                    if mode == "run":
                        if prog.logic:
                            with contextlib.redirect_stdout(buf):
                                run_program(prog)
                            out = buf.getvalue() or "برنامه بدون خروجی متنی اجرا شد."
                        elif prog.web_sections or prog.web_states:
                            out = "این فایل یک صفحه وب تعاملی است و در تب «پیش‌نمایش و ویرایش بصری» زنده اجرا می‌شود. برای تست دکمه‌ها، گزینه «تست کلیک (WASM)» را بزنید."
                        elif prog.server:
                            out = f"بخش سرور سالم است (پورت {prog.server.port}، مسیرها: {len(prog.server.routes)}، آپلود: {len(prog.server.upload_rules)})."
                        else:
                            out = "دستوری برای اجرا در این فایل پیدا نشد."
                    elif mode == "build_web":
                        h, ll, w = build_web(prog, fpath, out_dir=os.path.join(root_dir, "dist"))
                        out = f"خروجی وب ساخته شد:\n- {h}" + (f"\n- {w} ({os.path.getsize(w)} بایت)" if w else "")
                    elif mode == "build_native":
                        ll, b = build_native(prog, out_dir=build_dir)
                        out = f"خروجی مستقیم LLVM ساخته شد:\n- {ll}\n- {b}"
                    elif mode == "build_vps":
                        ll, b = build_server_native(prog, out_dir=build_dir)
                        out = f"سرور بومی مستقل LLVM ساخته شد:\n- {ll}\n- {b} ({os.path.getsize(b)} بایت)"
                    elif mode == "build_shared":
                        p_out = build_shared_host(prog, out_dir=os.path.join(root_dir, "dist", "shared_host"))
                        out = f"خروجی هاست اشتراکی ساخته شد:\n- {p_out}"
                    else:
                        out = "عملیات ناشناخته"
                    self._send_json({"ok": True, "output": out})
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e), "output": str(e)})
                return

            self._send_json({"ok": False, "error": "مسیر نامعتبر"}, code=404)

    print("==========================================")
    print(f"استودیوی زبان هادی (Hadi Studio v0.7.3 — تغییر لحظه‌ای) روی http://localhost:{port} روشن شد!")
    print("مرورگر گوشی را باز کن و آدرس بالا را وارد کن.")
    print("برای توقف: Ctrl + C")
    print("==========================================")
    httpd = _ReusableServer(("0.0.0.0", port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nاستودیوی زبان هادی با موفقیت متوقف شد.")
    finally:
        httpd.server_close()
