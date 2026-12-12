/* WattWise judge screen. Plain JS, polls /state every second (same API as the dashboard).

   The story on one screen:
     1. a judge gives the goal (voice or typing),
     2. the agent splits it into steps (live status),
     3. the approval card goes to the judge's own phone (QR code opens the phone page),
     4. approve -> the real relay switches, the meter confirms, and the saving counter moves.
   A red banner appears when the internet is gone, with what WattWise keeps doing locally. */

const $ = id => document.getElementById(id);
const { esc, fmt } = WW;
let st = null;
const ui = { goal: '', listening: false, connectUrl: '' };

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast.h);
  toast.h = setTimeout(() => t.classList.remove('show'), 3500);
}

const phonePath = () => `/app.html?site=${encodeURIComponent(WW.site)}`;
const mmss = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;

// ---------------- sections ----------------

const LOGO = '<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5 12 3l9 7.5V21H3z"/><path d="M13 7.5 9 13.5h3l-1 5 4.5-6.5h-3z" fill="#A9A4F7" stroke-width="1"/></svg>';
const MIC = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
const POWER = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg>';
const PHONE = '<svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#0B0B0F" stroke-width="1.8" aria-hidden="true"><rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18h2"/></svg>';
const NO_NET = '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#7CC4FF" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M2 8.8a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0"/><path d="M12 20h.01"/><path d="M3 3l18 18"/></svg>';

function bar() {
  const net = st.internet || {};
  const netPill = !net.checked
    ? '<span class="pill" style="--c:#B4B4BE"><i></i>جارٍ فحص الإنترنت…</span>'
    : net.online
      ? '<span class="pill" style="--c:#4ADE80"><i></i>متصل بالإنترنت</span>'
      : `<span class="pill off live" style="--c:#FFB35C"><i></i>بلا إنترنت · يعمل محليًا${net.forced ? ' (محاكاة)' : ''}</span>`;
  const meterPill = st.online
    ? `<span class="pill live" style="--c:#4ADE80"><i></i>العدّاد <b class="n">${fmt(st.meter.power_w, 0)} W</b></span>`
    : st.sensors_online
      ? '<span class="pill" style="--c:#FFB35C"><i></i>الحساسات متصلة · بلا عدّاد · لا إجراءات تلقائية</span>'
      : '<span class="pill" style="--c:#FF9C8A"><i></i>لا توجد قراءات · الوضع الآمن</span>';
  const brain = st.agent.brain || {};
  const brainPill = `<span class="pill brain" title="${esc(brain.reason_ar)}">العقل: ${brain.mode === 'llm' ? 'نموذج AI' : 'قواعد محلية'} + حارس السياسات</span>`;
  const sim = st.source === 'simulator';
  return `
    <div class="brand">${LOGO}<div><b dir="ltr">WattWise</b><small>${esc(st.site_name)}${sim ? ' · بيانات محاكاة' : ' · قراءات حقيقية'}</small></div></div>
    <span class="grow"></span>
    ${netPill}${meterPill}${brainPill}
    <button class="estop" data-act="estop">${POWER}إيقاف طارئ</button>`;
}

function offlineBanner() {
  const net = st.internet || {};
  if (!net.checked || net.online) return '';
  const w = net.local_work || {};
  return `
    <div class="offline">
      <div class="ttl">${NO_NET}<span>الإنترنت مقطوع منذ <span class="n">${mmss(net.since_s || 0)}</span>، وما زال <span dir="ltr">WattWise</span> يعمل</span>${net.forced ? '<span class="tag-sim">محاكاة للتجربة</span>' : ''}</div>
      <div class="sub">الذكاء الأساسي كله يعمل على اللابتوب والشبكة المحلية: القياس، وكشف الهدر، وبطاقة الموافقة على الهاتف، والإطفاء الحقيقي، والتحقق بالعدّاد.</div>
      <div class="cnt">
        <div><b class="n">${w.readings ?? 0}</b><span>قراءة عدّاد محفوظة</span></div>
        <div><b class="n">${w.detections ?? 0}</b><span>حالة هدر أو استهلاك غريب</span></div>
        <div><b class="n">${w.actions ?? 0}</b><span>إجراء بعد الموافقة</span></div>
        <div><b class="n">${w.verified ?? 0}</b><span>تحقّق بالعدّاد</span></div>
      </div>
      <div class="ok">
        ${(net.works_offline || []).map(x => `<span>${esc(x)}</span>`).join('')}
        ${(net.needs_internet || []).map(x => `<span class="x">${esc(x)} (يعود مع الإنترنت)</span>`).join('')}
      </div>
    </div>`;
}

const micOk = !!(window.SpeechRecognition || window.webkitSpeechRecognition);
const EXAMPLES = ['وفّر ٢٠٪ هذا الشهر دون المساس بالراحة', 'أبقِ الفاتورة تحت ٢٥ دينارًا', 'وفّر قدر الإمكان ولا تلمس الثلاجة'];

// Numbers inside the goal (15%, 25) in the light lavender, left-to-right.
const markNums = t => esc(t).replace(/([0-9٠-٩]+(?:[.,][0-9٠-٩]+)?\s*[%٪]?)/g, '<span class="n">$1</span>');

function goalPanel() {
  const offline = st.internet && st.internet.checked && !st.internet.online;
  const g = st.goal;
  const head = `<div class="step-h"><span class="dot ${g ? 'done' : 'now'}">${g ? '✓' : '1'}</span>الهدف</div>`;
  const form = `
    <div class="goal-row">
      <input id="goal-in" class="goal-in" placeholder="مثلًا: وفّر ٢٠٪ هذا الشهر" value="${esc(ui.goal)}" autocomplete="off" aria-label="الهدف">
      ${micOk ? `<button class="mic${ui.listening ? ' on' : ''}" data-act="mic" ${offline ? 'disabled title="الإدخال الصوتي في كروم يحتاج إنترنت. اكتب الهدف."' : ''} aria-label="قل الهدف بصوتك">${MIC}</button>` : ''}
      <button class="send" data-act="goal">${g ? 'غيّر' : 'إرسال'}</button>
    </div>`;
  if (!g) return `${head}
    <p class="goal-empty">أعطِ الوكيل هدفًا بكلماتك، لا سؤالًا. وهو يقسّمه إلى خطوات بنفسه.</p>
    <span class="spacer"></span>${form}
    <div class="chips">${EXAMPLES.map(e => `<button class="chip" data-act="example" data-text="${esc(e)}">${esc(e)}</button>`).join('')}</div>
    <div class="note">${micOk ? (offline ? 'الميكروفون في كروم يحتاج إنترنت، فاكتب الهدف. الوكيل نفسه يعمل محليًا.' : 'اضغط الميكروفون ليقول الحكم الهدف بصوته.') : 'اكتب الهدف.'}</div>`;
  return `${head}
    <p class="goal-q">«${markNums(g.text)}»</p>
    <span class="spacer"></span>${form}`;
}

function planPanel() {
  const head = n => `<div class="step-h"><span class="dot ${n}">${n === 'done' ? '✓' : '2'}</span>الخطة</div>`;
  if (!st.goal) return `${head('')}<p class="goal-empty muted">بانتظار هدف. فور وصوله يقسّمه الوكيل إلى خطوات هنا.</p>`;
  const all = WW.goalSteps(st);
  const track = all.map((s, i) => `<span class="${s.state}${s.state === 'active' && i === 4 ? ' wait' : ''}"></span>`).join('');
  const ci = all.findIndex(s => s.state === 'active' || s.state === 'halt');
  const now = ci < 0 ? '<b>كل الخطوات تمّت</b>' : `الخطوة <span class="n">${ci + 1}</span> من <span class="n">7</span>: <b>${esc(all[ci].label)}</b>`;
  const p = st.plan;
  const list = p && p.steps ? `<ol class="plan-list">${p.steps.slice(0, 6).map((x, i) =>
    `<li class="${p.tags[i] === 'T1' ? 't1' : ''}" style="animation-delay:${i * 0.08}s"><span class="k n">${i + 1}</span><span>${esc(x)}</span></li>`).join('')}</ol>` : '';
  return `${head('done')}
    ${list}
    <span class="spacer"></span>
    <div class="track" aria-hidden="true">${track}</div>
    <div class="track-now">${now}</div>
    <div class="legend"><span class="t"><b>كهرماني</b> = يحتاج موافقة بشرية</span><span class="a">${p && p.by === 'llm' ? 'خطة من نموذج AI' : 'خطة من القواعد'}، راجعها حارس السياسات</span></div>`;
}

// The hero: the request on the judge's phone, then what really happened (5 states).
function approvePanel() {
  const p = st.pending, last = st.last_approval;
  const qr = `api/connect/qr.svg?path=${encodeURIComponent(phonePath())}`;
  if (st.agent.estop) return ['stop', `
    <div class="step-h" style="color:#fff"><span class="big-ic">■</span></div>
    <h2 class="ask-t">الوكيل متوقّف</h2>
    <p class="ask-why">لن يشغّل أو يطفئ أي جهاز ولن يرسل طلبات. الأجهزة عادت لوضعها الطبيعي.</p>
    <span class="spacer"></span>
    <button class="sb" style="align-self:flex-start;background:#fff;color:#B42318;border:0" data-act="estop-release">أعِد تشغيل الوكيل</button>`];
  if (p) {
    const left = Math.max(0, p.expires_in_s);
    const pct = p.timeout_s ? (left / p.timeout_s * 100).toFixed(1) : 0;
    return ['pending', `
      <div class="step-h"><span class="pulse-dot"></span>الآن · بانتظار موافقة صاحب البيت</div>
      <div class="count n">${mmss(left)}</div>
      <div class="tbar"><div style="width:${pct}%"></div></div>
      <h2 class="ask-t">${esc(p.title)}</h2>
      <p class="ask-why">${esc(p.reason)} · يوفّر ≈ <b class="n">${fmt(p.details.saving_jod_per_hour, 3)} JD/h</b> (تقديري)</p>
      <span class="spacer"></span>
      <div class="phone-row">${PHONE}<b>الحكم يوافق أو يرفض من هاتفه</b><span class="spacer"></span><span class="qr"><img src="${qr}" alt="رمز QR لصفحة الموافقة"></span></div>
      <p class="rule">لا ردّ = لا تنفيذ. الصمت ليس موافقة.</p>
      <div class="backup"><button data-act="approve" data-id="${p.id}">احتياطي: موافقة من هنا</button><button data-act="reject" data-id="${p.id}">احتياطي: رفض من هنا</button></div>`];
  }
  if (last && ['approved', 'rejected', 'expired', 'blocked', 'cancelled'].includes(last.status)) {
    const dev = esc(last.device_name || 'الجهاز');
    const verified = (st.log || []).find(l => l.tier === 'OK' && /العدّاد أكّد/.test(l.message));
    const drop = verified && (verified.message.match(/([0-9]+)\s*واط/) || [])[1];
    const m = {
      approved: ['ok', '✓', 'تم، وتحقّق العدّاد', `وافق الحكم، والمقبس فصل ${dev} فعليًا.`,
        drop ? `<div class="verified n">−${drop} W</div><p class="ask-why">انخفاض مُقاس بالعدّاد، يُضاف إلى التوفير.</p>` : ''],
      rejected: ['no', '×', 'رفض الحكم، فلم يتغيّر شيء', `${dev} ما زال يعمل كما هو.`, ''],
      expired: ['no', '–', 'لم يردّ أحد، فلم يحدث شيء', 'الصمت ليس موافقة.', ''],
      blocked: ['block', '!', 'أوقفه حارس السياسات', 'قاعدة مكتوبة في الكود خارج الذكاء الاصطناعي، ولا يتجاوزها أي أمر.', ''],
      cancelled: ['no', '–', 'أُلغي الطلب', 'الوضع الآمن أو الإيقاف الطارئ.', ''],
    }[last.status];
    return [m[0], `
      <div class="step-h"><span class="big-ic">${m[1]}</span></div>
      <h2 class="ask-t">${m[2]}</h2>
      <p class="ask-why">${m[3]}</p>${m[4]}
      <span class="spacer"></span>${joinBox(qr)}`];
  }
  return ['', `
    <div class="step-h"><span class="dot">3</span>الموافقة من هاتف الحكم</div>
    <p class="goal-empty">عندما يجد الوكيل هدرًا، تصل بطاقة موافقة إلى الهاتف. لا شيء يتغيّر قبل الردّ.</p>
    <span class="spacer"></span>${joinBox(qr)}`];
}
function joinBox(qr) {
  return `<div class="join">
      <div class="qr"><img src="${qr}" alt="رمز QR يفتح صفحة الموافقة على الهاتف"></div>
      <div class="join-txt"><span>امسح الرمز بكاميرا الهاتف على شبكة الـ Wi-Fi نفسها.</span>
        <span class="join-url">${esc((ui.connectUrl || '') + phonePath())}</span>
        <span class="muted" style="font-size:14px">يعمل دون إنترنت: يكفي الراوتر نفسه أو نقطة اتصال.</span></div>
    </div>`;
}

function savingsPanel() {
  const s = st.savings || {};
  const p = s.projection;
  return `
    <div class="step-h"><span class="dot ${s.today_jod > 0 ? 'done' : ''}">4</span>التوفير المُقاس اليوم</div>
    <div class="save-v n" id="c-jod" data-keep>0.000</div>
    <p class="save-u">دينار${s.rate_w ? ` · <span class="rate"><i></i>نوفّر الآن <b class="n">${s.rate_w} W</b></span>` : ''}</p>
    <div class="save-row"><b class="n" id="c-kwh" data-keep>0.000</b><span>kWh</span></div>
    <div class="save-row"><b class="n" id="c-co2" data-keep>0.000</b><span>kg CO₂ لم تنبعث</span></div>
    <span class="spacer"></span>
    <div class="proj">
      <div class="t">لو استخدم ١٠٠٠ بيت أردني WattWise</div>
      ${p ? `<div class="row">
          <div><div class="v n">${Number(p.jod_year).toLocaleString('en')}</div><div class="l">دينار بالسنة</div></div>
          <div><div class="v n">${fmt(p.mwh_year, 1)}</div><div class="l">MWh بالسنة</div></div>
          <div><div class="v n">${p.co2_t_year == null ? '—' : fmt(p.co2_t_year, 1)}</div><div class="l">طن CO₂ بالسنة</div></div>
        </div><div class="src">${esc(p.how_ar)}</div>`
        : '<div class="muted" style="font-size:14px">يظهر بعد أول توفير يؤكّده العدّاد. لا نعرض أرقامًا غير مُقاسة.</div>'}
    </div>
    <div class="src">مُقاس بالعدّاد، لا تقدير. السعر <span class="n">${fmt(s.price_jod_per_kwh * 1000, 0)}</span> فلس/kWh · عامل CO₂ <span class="n">${s.co2_kg_per_kwh ?? '—'}</span> كغ/kWh (${esc((s.co2_source || '').split(':')[0])})</div>`;
}

function footBar() {
  const l = (st.log || [])[0];
  const sim = st.source === 'simulator';
  const net = st.internet || {};
  return `
    <div class="last">${l ? `<span class="when">آخر قرار <span class="n">${esc(l.clock)}</span></span><span class="msg">${esc(l.message)}</span>` : '<span class="when">لا قرارات بعد.</span>'}</div>
    <button class="sb" data-act="net" title="للتجربة فقط. أمام الحكّام: افصلوا كابل الإنترنت عن الراوتر.">${net.forced ? 'أعِد الإنترنت (محاكاة)' : 'اقطع الإنترنت (محاكاة)'}</button>
    ${sim ? '<button class="sb waste" data-act="waste">اصنع هدرًا (محاكي)</button>' : ''}
    <a class="sb" href="index.html?site=${encodeURIComponent(WW.site)}">اللوحة الكاملة</a>
    <button class="sb" data-act="reset">إعادة ضبط</button>`;
}

// ---------------- animated numbers ----------------
const shown = {};
function tween(id, to, dec) {
  const el = $(id);
  if (!el || to == null) { if (el) el.textContent = '—'; return; }
  const from = shown[id] ?? 0;
  if (Math.abs(from - to) < Math.pow(10, -dec) / 2) { el.textContent = to.toFixed(dec); shown[id] = to; return; }
  const t0 = performance.now();
  const step = now => {
    const k = Math.min(1, (now - t0) / 900);
    const v = from + (to - from) * (1 - Math.pow(1 - k, 3));
    el.textContent = v.toFixed(dec);
    if (k < 1) requestAnimationFrame(step); else shown[id] = to;
  };
  requestAnimationFrame(step);
}

function renderAll() {
  if (!st) return;
  const typing = document.activeElement && document.activeElement.id === 'goal-in';
  WW.render($('bar'), bar());
  WW.render($('offline'), offlineBanner());
  if (!typing) WW.render($('goal'), goalPanel());
  WW.render($('plan'), planPanel());
  const [cls, html] = approvePanel();
  $('approve').className = 'panel hero' + (cls ? ' ' + cls : '');
  WW.render($('approve'), html);
  WW.render($('savings'), savingsPanel());
  WW.render($('foot'), footBar());
  const s = st.savings || {};
  tween('c-jod', s.today_jod ?? 0, 3);
  tween('c-co2', s.today_co2_kg, 3);
  tween('c-kwh', s.today_kwh ?? 0, 3);
}

async function refresh() {
  try { st = await WW.getState(); renderAll(); } catch (e) { console.error(e); }
}
async function act(fn, okMsg) {
  try { await fn(); if (okMsg) toast(okMsg); } catch (e) { toast(e.message); }
  refresh();
}

// ---------------- voice ----------------
let recog = null;
function listen() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return;
  if (recog) { try { recog.stop(); } catch (e) { /* already stopped */ } return; }
  recog = new SR();
  recog.lang = 'ar-JO'; recog.interimResults = true; recog.maxAlternatives = 1;
  recog.onresult = e => {
    ui.goal = [...e.results].map(r => r[0].transcript).join(' ');
    const input = $('goal-in'); if (input) input.value = ui.goal;
  };
  recog.onerror = e => toast(e.error === 'network' ? 'الإدخال الصوتي في كروم يحتاج إنترنت. اكتب الهدف، فالوكيل يعمل محليًا.' : 'الميكروفون غير متاح هنا. اكتب الهدف.');
  recog.onend = () => { recog = null; ui.listening = false; renderAll(); if (ui.goal.trim()) toast('راجع النص ثم اضغط "إرسال".'); };
  ui.listening = true; renderAll();
  try { recog.start(); } catch (e) { recog = null; ui.listening = false; }
}

function sendGoal() {
  const input = $('goal-in');
  const text = (input ? input.value : ui.goal).trim();
  if (!text) { toast('اكتب الهدف أو قله بصوتك.'); return; }
  ui.goal = '';
  if (input) { input.value = ''; input.blur(); }
  return act(() => WW.post('/goal', { text }), 'استلم الوكيل الهدف وقسّمه إلى خطوات.');
}

WW.onAction({
  onError: e => toast(e.message),
  mic: () => listen(),
  goal: () => sendGoal(),
  example: d => { ui.goal = d.text; const i = $('goal-in'); if (i) { i.value = d.text; i.focus(); } },
  net: () => act(() => WW.api('POST', '/api/internet/simulate', { offline: !(st.internet && st.internet.forced) })),
  waste: () => act(() => WW.post('/scenario', { name: 'bedroom_empty_window' }), 'أصبحت الغرفة فارغة والجهاز يعمل. راقبوا الوكيل.'),
  reset: () => act(() => WW.post('/reset')),
  estop: () => act(() => WW.post('/estop')),
  'estop-release': () => act(() => WW.post('/estop/release'), 'عاد الوكيل للعمل. لن يتغيّر أي جهاز قبل موافقتك.'),
  approve: d => act(() => WW.post(`/approvals/${d.id}/approve`)),
  reject: d => act(() => WW.post(`/approvals/${d.id}/reject`)),
});
document.addEventListener('input', ev => { if (ev.target.id === 'goal-in') ui.goal = ev.target.value; });
document.addEventListener('keydown', ev => { if (ev.target.id === 'goal-in' && ev.key === 'Enter') sendGoal(); });

WW.api('GET', '/api/connect').then(c => { ui.connectUrl = c.url; renderAll(); }).catch(() => {});
refresh();
setInterval(refresh, 1000);
