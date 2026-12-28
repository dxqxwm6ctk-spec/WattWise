/* Shared helpers for the dashboard and the phone page. Plain JS, no framework. */

const WW = (() => {
  const params = new URLSearchParams(location.search);
  const site = params.get('site') || 'home';

  // Online copy: a link with ?key=... saves the control key on this phone/laptop, then hides it from the
  // address bar. The key is only needed to change a REAL device site (the lab); reading is open.
  let controlKey = '';
  try {
    if (params.get('key')) {
      localStorage.setItem('ww_key', params.get('key'));
      params.delete('key');
      history.replaceState(null, '', location.pathname + (params.toString() ? '?' + params : '') + location.hash);
    }
    controlKey = localStorage.getItem('ww_key') || '';
  } catch (e) { /* private mode: no saved key */ }

  // ---------- API ----------
  async function api(method, path, body) {
    const headers = body ? { 'Content-Type': 'application/json' } : {};
    if (controlKey && method !== 'GET') headers['X-Control-Key'] = controlKey;
    const res = await fetch(path, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || ('HTTP ' + res.status));
    return data;
  }
  const getState = () => api('GET', `/api/sites/${site}/state`);
  const post = (path, body) => api('POST', `/api/sites/${site}${path}`, body || {});

  // ---------- tiny DOM "morph" ----------
  // We render HTML strings, then copy only the differences into the live DOM.
  // Elements are kept, so CSS transitions (needle, bars, odometer) animate smoothly.
  function morph(from, to) {
    if (from.nodeType !== to.nodeType || from.nodeName !== to.nodeName) {
      from.replaceWith(to.cloneNode(true));
      return;
    }
    if (from.nodeType === 3 || from.nodeType === 8) {
      if (from.nodeValue !== to.nodeValue) from.nodeValue = to.nodeValue;
      return;
    }
    if (from.hasAttribute && from.hasAttribute('data-keep')) return; // e.g. the chart canvas
    for (const a of [...from.attributes]) if (!to.hasAttribute(a.name)) from.removeAttribute(a.name);
    for (const a of [...to.attributes]) if (from.getAttribute(a.name) !== a.value) from.setAttribute(a.name, a.value);
    if (from.tagName === 'INPUT' && document.activeElement !== from && from.value !== (to.getAttribute('value') || '')) {
      from.value = to.getAttribute('value') || '';
    }
    const f = [...from.childNodes], t = [...to.childNodes];
    for (let i = 0; i < Math.max(f.length, t.length); i++) {
      if (!f[i]) from.appendChild(t[i].cloneNode(true));
      else if (!t[i]) f[i].remove();
      else morph(f[i], t[i]);
    }
  }
  function render(root, html) {
    const tpl = document.createElement(root.tagName);
    tpl.innerHTML = html;
    for (const a of [...root.attributes]) tpl.setAttribute(a.name, a.value);
    morph(root, tpl);
  }

  // ---------- formatting ----------
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v)) ? '—' : Number(v).toFixed(d);

  // Gauge and odometer numbers shared by both views.
  function gauge(w, maxW) {
    const frac = Math.max(0, Math.min(1, (w || 0) / maxW));
    const color = frac > 0.75 ? '#FF9C8A' : frac > 0.5 ? '#FFB35C' : '#A9A4F7';
    return { frac, color, needleDeg: (-90 + frac * 180).toFixed(1) };
  }
  function odometer(kwh) {
    return Number(kwh || 0).toFixed(1).replace('.', '').padStart(6, '0').slice(-6).split('').map(Number);
  }

  // Steps of the goal plan, coloured by the agent's phase (same rules as the design).
  function goalSteps(st) {
    const order = { normal: 2, analyzing: 3, pending: 4, executing: 5, verified: 7, rejected: 4, expired: 4, offline: 4, stopped: -1 };
    const phase = st.agent.phase;
    const cur = st.goal ? (order[phase] ?? 2) : -1;
    const halted = ['rejected', 'expired', 'offline'].includes(phase);
    return st.steps.map((label, i) => {
      let s = i < cur ? 'done' : i === cur ? 'active' : 'todo';
      if (st.goal && halted && i === 4) s = 'halt';
      const m = {
        done: { tag: 'تم', color: '#B8F04A', text: '#D9D7CF', bg: '#161812', border: '#2E3A1C' },
        active: { tag: i === 4 ? 'ينتظر' : 'جارٍ', color: i === 4 ? '#F2B544' : '#B8F04A', text: '#ECEBE4', bg: i === 4 ? '#1E1A10' : '#1A2011', border: i === 4 ? '#5A4518' : '#4C6A20' },
        halt: { tag: phase === 'rejected' ? 'مرفوض' : phase === 'offline' ? 'بلا اتصال' : 'انتهت المهلة', color: '#E8553F', text: '#ECEBE4', bg: '#1E1412', border: '#4A2620' },
        todo: { tag: '', color: '#5E5C55', text: '#8E8C82', bg: 'transparent', border: '#23251F' },
      }[s];
      return { n: String(i + 1).padStart(2, '0'), label, state: s, ...m };
    });
  }

  function agentLabel(st) {
    const a = st.agent;
    if (!st.online && st.sensors_online) return { label: 'الحساسات متصلة · بلا عدّاد · لا إجراءات تلقائية', color: '#F2B544' };
    if (!st.online) return { label: 'لا توجد قراءات · الوضع الآمن', color: '#E8553F' };
    if (a.estop) return { label: 'متوقف (طوارئ)', color: '#E8553F' };
    if (a.safe_mode) return { label: 'الوضع الآمن · بلا اتصال', color: '#F2B544' };
    if (!st.goal) return { label: 'بانتظار هدف', color: '#8E8C82' };
    const label = { pending: 'بانتظار موافقة', analyzing: 'يحلّل', executing: 'ينفّذ', verified: 'تحقّق' }[a.phase] || 'يراقب';
    return { label, color: a.phase === 'pending' ? '#F2B544' : '#B8F04A' };
  }

  // NILM: "identifying the fingerprint..." while the meter changes, then what it was.
  // st.identify comes from backend/nilm.py identify_state(). Returns '' when there is nothing to show.
  function identify(st) {
    const f = st.identify;
    if (!f || f.status === 'idle') return '';
    const w = v => `<span class="mono" dir="ltr">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(Math.round(v))} W</span>`;
    const where = f.room_name ? ` في ${esc(f.room_name)}` : '';
    if (f.status === 'identifying') {
      return `<div class="idf busy" role="status" aria-live="polite">
        <span class="idf-ico"><i></i><i></i><i></i></span>
        <div class="idf-t"><b>جاري التعرّف على البصمة…</b>
          <span>تغيّر العدّاد${where} ${w(f.delta_w)}. ${f.ai
            ? 'لا بصمة تطابقه، فالذكاء الاصطناعي يحلّل الواط ومعامل القدرة.'
            : 'أنتظر حتى يثبت لأقارنه بالبصمات المحفوظة.'}</span></div>
        <span class="idf-bar"></span></div>`;
    }
    const cls = { recognised: 'ok', known: 'ok', unknown: 'unk', swap: 'unk', teach: 'ok', small: 'meh' }[f.outcome] || 'meh';
    const mark = { ok: '✓', unk: '?', meh: '·' }[cls];
    const pf = f.pf != null ? ` · <span class="mono" dir="ltr">PF ${fmt(f.pf, 2)}</span>` : '';
    const took = f.took_s ? ` · خلال <span class="mono" dir="ltr">${fmt(f.took_s, 0)}</span> ث` : '';
    const head = { recognised: 'تعرّفت على البصمة', known: 'تعرّفت على البصمة', unknown: 'جهاز بلا بصمة محفوظة',
                   teach: 'التقطت بصمة جديدة', small: 'انتهى الفحص', swap: 'البصمة مش مطابقة' }[f.outcome] || 'انتهى الفحص';
    return `<div class="idf ${cls}" role="status" aria-live="polite">
      <span class="idf-ico">${mark}</span>
      <div class="idf-t"><b>${head}: ${esc(f.title)}${f.outcome === 'unknown' && f.by ? ` <small class="idf-by">${f.by === 'ai' ? 'AI' : 'قواعد'}</small>` : ''}</b>
        <span>${w(f.step_w)}${pf}${where}${took} · ${esc(f.detail)}</span></div></div>`;
  }

  // A relay socket now feeds a different device (backend/swap.py): ask the owner. Same on every page.
  // Neutral card with a lavender border (no full-colour fill); works on the light and the dark pages.
  function swapCard(st) {
    const s = st.swap;
    if (!s) return '';
    const g = (s.guess && s.guess[0]) || { label: 'جهاز', kind: 'other' };
    const pf = s.pf != null ? ` · PF <span class="mono" dir="ltr">${fmt(s.pf, 2)}</span>` : '';
    const btn = 'min-height:40px;padding:0 14px;border-radius:12px;font:inherit;font-size:13.5px;font-weight:600;cursor:pointer';
    const q = s.back_name
      ? `بصمته تطابق <b>${esc(s.back_name)}</b> اللي عندنا. نحطّه على هذا المخرج؟`
      : `غالبًا <b>${esc(g.label)}</b>${s.by === 'ai' ? ' <small style="font-size:11px;font-weight:700;padding:1px 8px;border-radius:999px;background:#EEEDFE;color:#4C45C7">AI</small>' : ''}. هل هو جهاز جديد؟`;
    return `<div role="region" aria-label="جهاز آخر على مخرج الريليه" style="border:1.5px solid #A9A4F7;border-radius:18px;padding:14px;margin-bottom:12px;display:flex;flex-direction:column;gap:8px;line-height:1.7">
      <b style="font-size:15px">على ${esc(s.socket)} جهاز آخر غير ${esc(s.device_name)}</b>
      <span style="font-size:13.5px">العدّاد قاس <span class="mono" dir="ltr">${Math.round(s.watts)} W</span>${pf} لمّا تحرّك الريليه، وبصمة ${esc(s.device_name)} <span class="mono" dir="ltr">${s.expected_w} W</span>. ${q}</span>
      ${s.ai_reason ? `<span style="font-size:12.5px;opacity:.8">${esc(s.ai_reason)}</span>` : ''}
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${s.back_name
          ? `<button data-act="swap-yes" data-id="${s.id}" style="${btn};border:none;background:#A9A4F7;color:#0B0B0F">نعم، ${esc(s.back_name)}</button>`
          : (s.guess || [g]).slice(0, 2).map((x, i) => `<button data-act="swap-yes" data-id="${s.id}" data-k="${esc(x.kind)}" data-label="${esc(x.label)}"
              style="${btn};${i ? 'border:1.5px solid #A9A4F7;background:transparent;color:inherit' : 'border:none;background:#A9A4F7;color:#0B0B0F'}">أضِفه: ${esc(x.label)}</button>`).join('')}
        <button data-act="swap-no" data-id="${s.id}" style="${btn};border:1.5px solid currentColor;background:transparent;color:inherit">لا، هو نفس ${esc(s.device_name)}</button>
      </div></div>`;
  }
  // The two answers. after(msg) refreshes the page and shows a short note.
  function swapActions(after) {
    return {
      'swap-yes': async d => { const n = await post(`/swap/${d.id}/accept`, d.k ? { kind: d.k, name: d.label } : {}); await after(`صار «${n.name}» على هذا المخرج، ويظهر بخطّه في المختبر.`); },
      'swap-no': async d => { await post(`/swap/${d.id}/dismiss`); await after('تمام، حدّثت البصمة.'); },
    };
  }

  // Delegated click handling: <button data-act="name" data-id="..">
  function onAction(handlers) {
    document.addEventListener('click', async ev => {
      const el = ev.target.closest('[data-act]');
      if (!el) return;
      const fn = handlers[el.dataset.act];
      if (!fn) return;
      ev.preventDefault();
      try { await fn(el.dataset, el); } catch (e) { handlers.onError ? handlers.onError(e) : console.error(e); }
    });
  }

  // ---------- bill photo ----------
  // Shrink the photo in the browser (max 1600 px, JPEG) so it uploads fast on a hotspot.
  // Works for any image the browser can open (also iPhone photos). Nothing is kept on the phone.
  function shrinkPhoto(file, maxSide = 1600) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        const k = Math.min(1, maxSide / Math.max(img.width, img.height));
        const c = document.createElement('canvas');
        c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        resolve(c.toDataURL('image/jpeg', 0.85));
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('تعذّر فتح الصورة.')); };
      img.src = url;
    });
  }
  // A bill to upload: a photo (made smaller first) or a PDF (sent as it is), as a data: URL.
  const MAX_FILE = 3_500_000;   // same limit as the server
  function fileData(file) {
    const pdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name);
    if (!pdf) return shrinkPhoto(file);
    if (file.size > MAX_FILE) return Promise.reject(new Error('الملف كبير جدًا (الحد ٣٫٥ ميغا). أرسل صورة للفاتورة.'));
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = () => reject(new Error('تعذّر فتح الملف.'));
      r.readAsDataURL(file);
    });
  }

  const billStatus = () => api('GET', '/api/bill/status');
  const billPhoto = async file => post('/bill/photo', { image_b64: await fileData(file) });
  const billManual = m => post('/bill/manual', {
    kwh: Number(m.kwh), days: m.days ? Number(m.days) : null, amount_jod: m.amount ? Number(m.amount) : null });

  // Voice input (Web Speech API) explained in plain Arabic. Chrome sends the audio to Google, so it needs
  // internet, and the browser only allows the microphone on https:// or on this laptop (127.0.0.1/localhost).
  function micError(e) {
    const err = e && e.error;
    if (err === 'not-allowed' || err === 'service-not-allowed') {
      return window.isSecureContext
        ? 'المتصفح منع الميكروفون. اضغط على القفل بجانب العنوان واسمح بالميكروفون، أو اكتب الأمر.'
        : 'المتصفح لا يسمح بالميكروفون على عنوان مثل 192.168.x.x. افتح الصفحة من نفس اللابتوب على 127.0.0.1، أو اكتب الأمر.';
    }
    if (err === 'network') return 'الإدخال الصوتي في كروم يحتاج إنترنت. اكتب الأمر، فالوكيل يعمل محليًا.';
    if (err === 'no-speech') return 'لم أسمع شيئًا. اضغط على الميكروفون وتكلّم مباشرة.';
    if (err === 'audio-capture') return 'لا يوجد ميكروفون موصول بهذا الجهاز.';
    return 'الميكروفون غير متاح هنا. اكتب الأمر بدلًا من ذلك.';
  }

  return { site, api, getState, post, render, esc, fmt, gauge, odometer, goalSteps, agentLabel, onAction, identify, swapCard, swapActions,
           fileData, billStatus, billPhoto, billManual, micError };
})();
