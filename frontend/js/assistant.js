// The assistant chat page (assistant.html): talk to WattWise like a messaging app.
// Same API as the phone app (GET/POST /api/sites/{site}/chat). The agent's own messages
// (approval requests, warnings) appear in the conversation. Nothing switches without a "yes".

const $ = id => document.getElementById(id);
const esc = WW.esc;
let st = null;            // latest state (numbers, pending approval)
let chat = { messages: [], starters: [] };
let thinking = false;
let reading = false;      // thinking about an attached bill (a photo takes longer)
let seen = '';            // pending approval + newest alert: reload the chat when the agent writes

const SITES = [['home', 'البيت'], ['building', 'المبنى (١٠ غرف)'], ['lab', 'المختبر']];
const ICONS = {
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
  plug: '<path d="M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v3"/>',
  bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  report: '<path d="M4 19V5M4 19h16M8 15l4-4 3 3 5-6"/>',
};
const SPARK = '<svg viewBox="0 0 24 24"><path d="M12 3c.6 4.6 2.4 6.4 7 7-4.6.6-6.4 2.4-7 7-.6-4.6-2.4-6.4-7-7 4.6-.6 6.4-2.4 7-7z"/><path d="M19 15c.3 1.8 1 2.6 2.8 2.8-1.8.3-2.5 1-2.8 2.8-.3-1.8-1-2.5-2.8-2.8 1.8-.2 2.5-1 2.8-2.8z"/></svg>';
const CLIP = '<svg class="clip" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg>';
// WattWise mark: lavender house with a bolt (same as the app icon).
const MARK = '<svg viewBox="0 0 24 24" fill="none" stroke="#A9A4F7" stroke-width="1.8" stroke-linejoin="round"><path d="M5.5 10.5 12 5l6.5 5.5V18a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1z"/><path d="M13 8.5 10.3 13h1.9l-.8 3.5L14 12h-1.9z" fill="#A9A4F7" stroke-width=".8"/></svg>';

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast.h);
  toast.h = setTimeout(() => t.classList.remove('show'), 3500);
}

// ---------- data ----------

async function loadState() {
  try { st = await WW.getState(); } catch (e) { return; }
  renderKpis();
  const key = `${st.pending && st.pending.id}|${st.alerts && st.alerts.last_id}|${st.last_approval && st.last_approval.status}`;
  if (key !== seen) { seen = key; loadChat(); } else if (st.pending) renderMsgs();   // countdown
}

async function loadChat() {
  if (thinking) return;
  try { chat = await WW.api('GET', `/api/sites/${WW.site}/chat`); } catch (e) { return; }
  if (!thinking) renderMsgs();
}

async function send(text) {
  text = (text || '').trim();
  if (!text || thinking) return;
  $('chat-text').value = '';
  thinking = true;
  chat.messages.push({ id: 'local', role: 'user', kind: 'text', text, data: {}, suggestions: [] });
  renderMsgs();
  try { await WW.post('/chat', { text }); } catch (e) { toast(e.message); }
  thinking = false;
  await loadChat();
}

// The + button: a photo or PDF of the bill. The server reads it once and never saves it.
async function sendFile(file) {
  if (thinking) return;
  thinking = reading = true;
  chat.messages.push({ id: 'local', role: 'user', kind: 'file', text: 'أرسلت فاتورة', data: {}, suggestions: [] });
  renderMsgs();
  try { await WW.post('/chat/file', { file_b64: await WW.fileData(file) }); } catch (e) { toast(e.message); }
  thinking = reading = false;
  await loadChat();
}

// ---------- rendering ----------

function renderSites() {
  $('sites').innerHTML = SITES.map(([k, label]) =>
    `<a href="assistant.html?site=${k}" class="${k === WW.site ? 'sel' : ''}"><span>${label}</span></a>`).join('');
  // Menu links keep the open site.
  document.querySelectorAll('[data-keep-site]').forEach(a => {
    const [path, hash] = a.getAttribute('href').split('#');
    a.setAttribute('href', `${path.split('?')[0]}?site=${WW.site}${hash ? '#' + hash : ''}`);
  });
  const rep = $('nav-report');
  if (rep) rep.href = `api/sites/${WW.site}/report`;
}

function renderKpis() {
  const a = st.agent || {};
  const b = st.bill, sv = st.savings || {};
  const stop = a.estop ? 'متوقف (إيقاف طوارئ)' : !st.online ? 'لا توجد قراءات من العدّاد' : a.safe_mode ? 'وضع الأمان' : '';
  const goal = st.goal && st.goal.bill_target_jd;
  WW.render($('kpis'), `
    ${stop ? `<div class="kp stop"><div class="k">الوكيل</div><div class="v">${stop}</div></div>`
           : `<div class="kp"><div class="k">الاستهلاك الآن</div><div class="v n">${WW.fmt(st.meter.power_w / 1000, 2)} <small>kW</small></div></div>`}
    <div class="kp"><div class="k">فاتورة الشهر حتى الآن</div><div class="v n">${WW.fmt(b.bill_now, 2)} <small>دينار</small></div></div>
    <div class="kp"><div class="k">المتوقع آخر الشهر</div><div class="v n">${WW.fmt(b.bill_projected, 1)} <small>${goal ? '/ ' + goal : 'دينار'}</small></div></div>
    <div class="kp"><div class="k">التوفير المُقاس</div><div class="v n good">${WW.fmt(sv.jod || 0, 3)} <small>دينار</small></div></div>`);
}

function avatarRow(inner) {
  return `<div class="ai"><span class="av">${MARK}</span><div class="ai-body">${inner}</div></div>`;
}

function extra(m) {
  const d = m.data || {};
  const id = String(m.id).slice(1);
  switch (m.kind) {
    case 'why':
      return (d.bars && d.bars.length ? `<div class="box">${d.bars.map(b => `<div class="bar"><span>${esc(b.name)}</span>
          <span class="t"><i style="width:${b.share}%"></i></span><b class="n">${b.share}%</b></div>`).join('')}</div>` : '')
        + (d.action ? `<p style="color:var(--body);font-size:14px;margin-top:8px">${esc(d.action)}</p>` : '');
    case 'devices':
      return `<div class="box">${d.items.map(x => `<div class="dev"><span class="nm">${esc(x.name)}
          <small>${esc(x.room)}${x.protected ? ' · محمي، يعمل دائمًا' : ''}</small></span>
          ${x.empty_room ? '<span class="tag">الغرفة فاضية</span>' : ''}<b class="n">${x.w} W</b></div>`).join('')}
          ${d.more ? `<div class="note">و${d.more} أجهزة صغيرة كمان</div>` : ''}</div>`
        + (d.warning ? `<div class="warn-line">${esc(d.warning)}</div>` : '');
    case 'plan':
      return `<div class="box${d.state === 'open' ? ' acc' : ''}">
        <div class="box-h">فحصها حارس الأمان</div>
        ${d.items.map(i => `<div class="row"><span class="${i.ok ? 'ok' : 'no'}">${i.ok ? '✓' : '✕'}</span>
          <div>${esc(i.label)}${i.why ? `<small>${esc(i.why)}</small>` : ''}</div></div>`).join('')}
        ${d.state === 'open' ? `<div class="btns"><button class="btn btn-quiet" data-act="plan-no" data-id="${id}">لا</button>
          <button class="btn btn-primary" data-act="plan-yes" data-id="${id}">نعم، نفّذ</button></div>
          <div class="note">ما بنفّذ إشي بدون موافقتك.</div>`
          : d.state === 'done' ? '<div class="done">نفّذتها بعد موافقتك ✔</div>'
          : d.state === 'cancelled' ? '<div class="gone">رفضت، فما عملت إشي</div>' : ''}
      </div>`;
    case 'goal':
      return d.steps && d.steps.length ? `<div class="box"><div class="box-h">خطة الوكيل</div>
        ${d.steps.map((s, i) => `<div style="font-size:13.5px;color:var(--body)">${i + 1}. ${esc(s)}</div>`).join('')}</div>` : '';
    case 'report':
      return `<div class="box"><a href="${esc(d.html.slice(1))}" target="_blank" rel="noopener">افتح تقرير التوفير</a> ·
        <a href="${esc(d.txt.slice(1))}">نزّل التقرير الأسبوعي (نص)</a></div>`;
    case 'bill':
      return `<div class="box"><div class="box-h">تحليل الفاتورة</div><ul class="bill-list">
        ${[...d.explanation, ...d.checks].map(x => `<li>${esc(x)}</li>`).join('')}
        ${d.ideas.map(x => `<li class="idea">${esc(x)}</li>`).join('')}</ul>
        <div class="note">${esc(d.note)} الملف لم يُحفظ.</div></div>`;
    default:
      return d.open_bill ? `<a class="btn btn-quiet btn-sm" href="index.html?site=${WW.site}#more-analyst">أدخل الأرقام يدويًا</a>` : '';
  }
}

function approvalMsg(m) {
  const d = m.data;
  const p = st && st.pending;
  if (d.status === 'pending' && p && p.id === d.approval_id) {
    const left = p.expires_in_s, mm = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
    return avatarRow(`<div class="appr">
      <div class="top"><span class="pill">● نحتاج موافقتك</span><span class="timer n">${mm}</span></div>
      <h3>${esc(p.title)}</h3><p>${esc(p.reason)}</p>
      <div class="btns"><button class="btn btn-quiet" data-act="reject" data-id="${p.id}">لا، اتركه</button>
        <button class="btn btn-acc" data-act="approve" data-id="${p.id}">نعم، نفّذ</button></div>
      <div class="foot">إن لم تردّ، لن نفعل شيئًا.</div></div>`);
  }
  const label = { approved: ['وافقت', 'done'], rejected: ['رفضت، فما عملنا إشي', 'gone'], expired: ['ما وصل رد، فما عملنا إشي', 'gone'],
                  pending: ['بانتظار موافقتك', 'gone'] }[d.status] || ['أُلغي الطلب', 'gone'];
  const verified = d.verified && d.power_before != null && d.power_after != null
    ? `<div class="done n">العدّاد أكّد: ${Math.round(d.power_before)} W ← ${Math.round(d.power_after)} W</div>` : '';
  return avatarRow(`<div class="box"><div class="box-h">طلب موافقة من WattWise</div>
    <b>${esc(m.text)}</b><div style="font-size:13.5px;color:var(--body)">${esc(d.reason)}</div>
    <div class="${label[1]}">${label[0]}</div>${verified}</div>`);
}

function alertMsg(m) {
  const d = m.data;
  const live = ((st && st.alerts && st.alerts.items) || []).find(a => a.id === d.alert_id);
  const open = d.active && !d.user_state && !(live && live.user_state);
  return avatarRow(`<div class="box${open ? ' acc' : ''}"><b>${esc(m.text)}</b>
    <div style="font-size:13.5px;color:var(--body)">${esc(d.body)}</div>
    ${open ? `<div class="btns" style="justify-content:flex-end">
      <button class="btn btn-quiet btn-sm" style="flex:none" data-act="alert-dismiss" data-id="${d.alert_id}">تجاهل</button>
      ${live && live.can_act ? `<button class="btn btn-primary btn-sm" style="flex:none" data-act="alert-act" data-id="${d.alert_id}">أطفئه؟</button>` : ''}</div>` : ''}
  </div>`);
}

function renderMsgs() {
  const box = $('msgs');
  const msgs = chat.messages || [];
  let html;
  if (!msgs.length && !thinking) {
    html = `<div class="hello"><div class="orb">${SPARK}</div><h1>أهلًا، شو بدك نعمل اليوم؟</h1>
      <p>اسألني أو أعطيني أمر. ما بطفّي إشي بدون موافقتك.</p>
      <p><span class="tag" style="${chat.brain === 'llm' ? '' : 'background:var(--neutral);color:var(--body)'}">${chat.brain === 'llm' ? 'يعمل بـ Claude' : 'بدون Claude الآن: أسئلة وأوامر معروفة'}</span></p></div>
      <div class="sugs">${(chat.starters || []).map(s => `<button class="sug" data-act="say" data-text="${esc(s.text)}">
        <span class="ic"><svg viewBox="0 0 24 24">${ICONS[s.icon] || ICONS.bolt}</svg></span><b>${esc(s.title)}</b><small>${esc(s.sub)}</small></button>`).join('')}</div>`;
  } else {
    html = msgs.map(m => {
      if (m.role === 'user') return `<div class="me">${m.kind === 'file' ? CLIP : ''}${esc(m.text)}</div>`;
      if (m.kind === 'approval') return approvalMsg(m);
      if (m.kind === 'alert') return alertMsg(m);
      return avatarRow(`<p>${esc(m.text)}</p>${extra(m)}`);
    }).join('') + (thinking ? avatarRow(`<div class="typing"><i></i>${reading ? 'عم بقرأ الفاتورة، ممكن تاخذ دقيقة…' : 'عم بفكّر…'}</div>`) : '');
  }
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  WW.render(box, html);
  if (atBottom || thinking) box.scrollTop = box.scrollHeight;

  const last = [...msgs].reverse().find(m => m.role === 'agent');
  const chips = thinking || !last ? [] : (last.suggestions || []);
  WW.render($('chips'), chips.map(c =>
    `<button class="chip" data-act="say" data-text="${esc(c)}">${esc(c)}</button>`).join(''));
  $('send').disabled = thinking;
}

// ---------- mic (Web Speech API, Arabic) ----------

let recog = null;
function listen() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast('المتصفح هذا ما بيدعم الإدخال الصوتي. جرّب كروم، أو اكتب رسالتك.'); return; }
  if (recog) { try { recog.stop(); } catch (e) { /* already stopped */ } return; }
  recog = new SR();
  recog.lang = 'ar-JO'; recog.interimResults = true; recog.maxAlternatives = 1;
  recog.onresult = e => {
    const r = e.results[e.results.length - 1];
    $('chat-text').value = r[0].transcript;
    if (r.isFinal) send(r[0].transcript);
  };
  recog.onerror = e => toast(WW.micError(e));
  recog.onend = () => { recog = null; $('mic').classList.remove('on'); $('chat-text').placeholder = 'اكتب لـ WattWise…'; };
  $('mic').classList.add('on');
  $('chat-text').placeholder = 'عم بسمعك…';
  try { recog.start(); } catch (e) { recog = null; $('mic').classList.remove('on'); }
}

// ---------- actions ----------

async function act(fn) {
  try { await fn(); } catch (e) { toast(e.message); }
  await loadState();
  await loadChat();
}

WW.onAction({
  say: d => send(d.text),
  mic: () => listen(),
  attach: () => { if (!thinking) $('chat-file').click(); },
  'new-chat': () => act(() => WW.post('/chat/new')),
  'plan-yes': d => act(() => WW.post(`/chat/${d.id}/confirm`)),
  'plan-no': d => act(() => WW.post(`/chat/${d.id}/cancel`)),
  approve: d => act(() => WW.post(`/approvals/${d.id}/approve`)),
  reject: d => act(() => WW.post(`/approvals/${d.id}/reject`)),
  'alert-act': d => act(() => WW.post(`/alerts/${d.id}/act`)),
  'alert-dismiss': d => act(() => WW.post(`/alerts/${d.id}/dismiss`)),
  estop: () => act(() => WW.post('/estop')),
  'nav-toggle': (d, el) => { const o = document.querySelector('.side').classList.toggle('open'); el.setAttribute('aria-expanded', o); },
  onError: e => toast(e.message),
});

$('chat-form').addEventListener('submit', ev => { ev.preventDefault(); send($('chat-text').value); });
$('chat-text').addEventListener('keydown', ev => {
  if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); send($('chat-text').value); }
});

$('chat-file').addEventListener('change', ev => {
  const file = ev.target.files[0];
  ev.target.value = '';          // so the same file can be picked again
  if (file) sendFile(file);
});

renderSites();
loadState();
loadChat();
setInterval(loadState, 1000);
setInterval(loadChat, 8000);
