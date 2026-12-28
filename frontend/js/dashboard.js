/* WattWise dashboard: polls the backend every second and renders the page.

   Layout ("house plan"):
     right column  = the agent: goal, its steps, the request that needs the user, the decision log
     main area     = key numbers, the house drawn as a floor plan (click a device to switch it),
                     the "actual vs without agent" chart, then a few extra tools (closed by default).
*/

const { esc, fmt } = WW;
const $ = id => document.getElementById(id);

const SITE_SCALE = { home: { unit: 'kW' }, building: { unit: 'kW' }, lab: { unit: 'W' } };
const scale = SITE_SCALE[WW.site] || SITE_SCALE.home;
// [key, name, tag]. The lab is the real ESP32 + PZEM; the other two are simulated.
const SITES = [['home', 'بيت العائلة', 'محاكاة'], ['building', 'مبنى مكاتب صغير', 'محاكاة'], ['lab', 'غرفة المختبر', 'حقيقي']];
const ui = {
  confirmId: null, emptyMin: '', goalText: 'أبقِ فاتورة هذا الشهر تحت 30 دينارًا دون إزعاج أحد في البيت',
  cmd: { text: '', res: null, busy: false, msg: '' }, listening: false,
  heater: { hint: '', res: null, busy: false, msg: '' },
  pump: { init: false, days: [], part: 'morning', max: 30, res: null, busy: false, msg: '' },
  why: { res: null, busy: false }, rep: { text: '', busy: false },
  bill: { status: null, busy: false, res: null, msg: '', manual: false, kwh: '', days: '', amount: '' },
  teach: { room: null, text: '', busy: false, lastMsg: 0 },
  logAll: false, editGoal: false, planOpen: false,
};
let st = null;
let chart = null;

const unitAr = scale.unit === 'kW' ? 'كيلوواط' : 'واط';
const powerStr = w => scale.unit === 'kW' ? fmt((w || 0) / 1000, 2) : fmt(w, 0);
const isSim = () => st && st.source === 'simulator';

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast.h);
  toast.h = setTimeout(() => t.classList.remove('show'), 3500);
}

// ---------------- top bar ----------------

function sitesNav() {
  return SITES.map(([k, label, tag]) => {
    const sel = k === WW.site;
    // Honest label for the site that is open: what the data really is right now.
    const real = sel ? !isSim() : tag === 'حقيقي';
    const t = sel ? (isSim() ? 'محاكاة' : 'حقيقي') : tag;
    return `<a href="index.html?site=${k}" class="${sel ? 'sel' : ''}"${sel ? ' aria-current="page"' : ''}>
      <span>${label}</span><span class="site-tag${real ? ' real' : ''}">${t}</span></a>`;
  }).join('');
}

// Bottom of the side menu: what the agent is doing, and how it is connected.
function agentStatus() {
  const a = WW.agentLabel(st);
  const col = a.color === '#E8553F' ? 'var(--red)' : a.color === '#F2B544' ? 'var(--need)' : a.color === '#8E8C82' ? 'var(--sub)' : 'var(--good)';
  const net = st.internet && !st.internet.online
    ? '<span style="color:var(--info)"><i></i>بلا إنترنت · يعمل محليًا</span>'
    : '<span style="color:var(--good)"><i></i>متصل</span>';
  const brain = st.agent.brain && st.agent.brain.mode === 'llm' ? 'نموذج AI + حارس السياسات' : 'قواعد محلية + حارس السياسات';
  return `<span style="color:${col}"><i></i>الوكيل: ${esc(a.label)}</span>${net}<span style="color:var(--acc-ink)"><i></i>${brain}</span>`;
}

// Page heading: the date and ONE sentence that says what matters now.
function headLine() {
  const a = st.agent;
  if (!st.online) return 'لا تصل قراءات من العدّاد، والأجهزة عادت لوضعها الطبيعي';
  if (a.estop) return 'الوكيل متوقّف بالإيقاف الطارئ';
  if (st.pending) return 'الوكيل يحتاج ردّك على أمر واحد';
  if (!st.goal) return 'أعطِ الوكيل هدفًا، وهو يتولّى الباقي';
  return { analyzing: 'الوكيل يحلّل ما يحدث الآن', executing: 'وصلت موافقتك، والوكيل ينفّذ',
    verified: 'تم، وأكّد العدّاد النتيجة', rejected: 'رفضتَ الطلب، فلم يتغيّر شيء',
    expired: 'انتهى الوقت دون ردّك، فلم يتغيّر شيء' }[a.phase] || 'لا يوجد هدر الآن';
}
function head() {
  const days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت'];
  const d = new Date();
  const src = isSim()
    ? '<span class="chip-tag">بيانات محاكاة</span>'
    : st.online ? '<span class="chip-tag real"><i></i>قراءات حقيقية · ESP32 + PZEM</span>'
      : st.sensors_online ? '<span class="chip-tag off"><i></i>حسّاسات ESP32 · بلا عدّاد</span>'
        : '<span class="chip-tag off"><i></i>ESP32 · غير متصل</span>';
  return `<div class="head-t">
      <p class="head-date">${days[d.getDay()]} <span class="n">${d.getDate()}/${d.getMonth() + 1}</span> · <span class="n">${esc(st.clock)}</span> · ${esc(st.site_name || '')}</p>
      <h1>${headLine()}</h1>
    </div>${src}`;
}

// Simulator scenarios (only when the data comes from the simulator).
function demoBar() {
  return `<span class="demo-label">محاكي</span>
    <button class="btn btn-quiet btn-sm" data-act="scenario" data-name="bedroom_empty_window">${esc(st.demo_label || 'غرفة فارغة والشباك مفتوح')}</button>
    <select id="scenario-pick" aria-label="سيناريوهات أخرى">
      <option value="">سيناريو آخر…</option>
      <option value="heat_wave">موجة حر</option>
      <option value="holiday">عطلة (البيت فارغ)</option>
      <option value="sensor_fault">عطل في الحسّاسات</option>
      <option value="unknown_load">حمل غريب (جهاز غير مسجّل)</option>
      <option value="ev_arrives">وصول السيارة الكهربائية وبدء الشحن</option>
      <option value="overload">حمل زائد (تيار قريب من الحد)</option>
      <option value="stranger_device">جهاز غريب ٦٠ واط في المطبخ</option>
      <option value="pump_forgotten">نسيان مضخة الخزان شغّالة</option>
      <option value="normal">العودة إلى الوضع الطبيعي</option>
    </select>`;
}

// ---------------- key numbers ----------------

// Three numbers only, money first: what you saved, where the bill is heading, what is used now.
function kpis() {
  const b = st.bill, s = st.savings, m = st.meter;
  const goalJd = st.goal && st.goal.bill_target_jd;
  const over = goalJd && b.bill_projected > goalJd;
  const pct = goalJd ? Math.min(100, b.bill_projected / goalJd * 100) : 0;
  const cell = (cls, k, v, unit, sub) => `<div class="num-cell ${cls}">
      <span class="num-k">${k}</span><span class="num-v">${v}<small>${unit}</small></span>${sub}</div>`;
  const goalLine = goalJd
    ? `<div class="goal-bar"><div style="width:${pct.toFixed(1)}%"></div></div>
       <span class="num-s goal-s">${over ? 'أعلى من هدفك' : 'ضمن هدفك'} · الحد <span class="n">${fmt(goalJd, 2)}</span> دينار</span>`
    : '<span class="num-s">لا يوجد هدف بعد</span>';
  return cell('money', 'وفّرتَ هذا الشهر · مُقاس', fmt(s.jod, 3), 'JD',
      `<span class="num-s"><span class="n">${fmt(s.kwh, 2)} kWh</span>${s.co2_kg === null ? '' : ` · <span class="n">${fmt(s.co2_kg, 2)} kg CO₂</span>`}</span>`)
    + cell(over ? 'warn' : '', 'الفاتورة المتوقّعة آخر الشهر', fmt(b.bill_projected, 2), 'JD', goalLine)
    + cell('', 'الاستهلاك الآن', powerStr(m.power_w), scale.unit,
      `<span class="num-s">حتى الآن هذا الشهر <span class="n">${fmt(b.bill_now, 2)} JD · ${fmt(b.kwh_now)} kWh</span></span>`);
}

// AI layer 1: the meter reads something the known devices do not explain.
function anomalyBox() {
  const a = st.anomaly;
  if (!a || !a.open) return '';
  const what = a.kind === 'extra'
    ? `العدّاد ≈ ${a.power_w} واط والمتوقع ≈ ${a.expected_w} واط: زيادة ≈ ${a.residual_w} واط مصدرها غير معروف.`
    : `العدّاد أقل من المتوقع بنحو ${-a.residual_w} واط: ربما يوجد جهاز مفصول أو معطّل.`;
  return `<div class="box warn"><span class="box-title" style="display:flex;gap:8px;align-items:center"><span class="ai-chip">AI</span>استهلاك غير معتاد</span><span class="box-sub">${what}</span></div>`;
}

// ---------------- agent column: goal ----------------

// "Tell me after the room is empty for N minutes": the user's choice, per site.
const EMPTY_MINS = [0, 1, 5, 10, 15, 30];
function emptyDelay() {
  const e = st.empty_delay;
  if (!e) return '';
  const cur = e.is_default ? 0 : e.minutes;
  const chips = EMPTY_MINS.map(n => `<button data-act="empty-delay" data-min="${n}" class="${cur === n ? 'sel' : ''}">${n ? n + ' د' : 'فورًا'}</button>`).join('');
  return `<div style="margin-top:14px;display:flex;flex-direction:column;gap:8px">
    <div class="lbl"><span>متى أنبّهك أن الغرفة فارغة؟</span></div>
    <p style="margin:0;font-size:13px;color:var(--sub);line-height:1.6">نرسل لك التنبيه فقط بعد أن تبقى الغرفة فارغة (لا حركة) هذه المدة.
      الآن: <b>${cur ? `بعد ${fmt(cur, cur % 1 ? 1 : 0)} دقيقة` : 'فورًا (للعرض)'}</b></p>
    <div class="seg" style="flex-wrap:wrap">${chips}</div>
    <div style="display:flex;gap:8px;align-items:center">
      <input class="field" type="number" id="empty-min" min="0" max="120" inputmode="numeric" value="${esc(ui.emptyMin)}" placeholder="مدة أخرى" aria-label="مدة أخرى بالدقائق" style="width:110px;height:36px">
      <span style="font-size:13px;color:var(--sub)">دقيقة</span>
      <button class="btn btn-quiet" data-act="empty-delay-custom">احفظ</button>
    </div>
  </div>`;
}

function goal() {
  const b = st.bill, g = st.goal;
  const form = `<div class="goal-form">
      <textarea class="field" id="goal-text" rows="2" aria-label="اكتب هدفك بكلماتك"
        placeholder="مثلًا: أريد ألّا تتجاوز الفاتورة ٢٥ دينارًا دون أن يشعر أحد بفرق">${esc(ui.goalText)}</textarea>
      <div style="display:flex;gap:8px">
        <button class="btn btn-primary" data-act="set-goal">${g ? 'اعتمد الهدف الجديد' : 'ابدأ'}</button>
        ${g ? '<button class="btn btn-quiet" data-act="goal-edit">إلغاء</button>' : ''}
      </div>
    </div>`;
  if (!g) return `<div class="lbl"><span>الهدف</span></div>
    <p class="goal-text" style="font-size:15px;font-weight:500;color:var(--sub)">اكتب للوكيل ما تريد تحقيقه، وهو يقسّمه إلى خطوات.</p>${form}${emptyDelay()}`;
  const goalJd = g.bill_target_jd;
  const over = goalJd && b.bill_projected > goalJd;
  const links = ui.editGoal || ui.cancelGoal ? '' : `<span style="display:flex;gap:14px">
      <button class="btn-link" data-act="goal-edit">غيّر الهدف</button>
      <button class="btn-link" data-act="goal-cancel-ask" style="color:var(--red)">ألغِ الهدف</button></span>`;
  // Cancelling asks once: the agent stops, and a request waiting on the phone is cancelled too.
  const ask = !ui.cancelGoal ? '' : `<div class="goal-form" role="alertdialog" aria-label="إلغاء الهدف">
      <p style="margin:0;font-size:14px;line-height:1.6">نلغي هذا الهدف؟ الوكيل يتوقّف عن العمل عليه${st.pending ? '، ويُلغى طلب الموافقة المنتظر' : ''}. الأجهزة تبقى كما هي.</p>
      <div style="display:flex;gap:8px">
        <button class="btn btn-danger" data-act="goal-cancel">نعم، ألغِ الهدف</button>
        <button class="btn btn-quiet" data-act="goal-cancel-no">لا</button>
      </div></div>`;
  return `<div class="lbl"><span>الهدف</span>${links}</div>
    <p class="goal-text">${esc(g.text)}</p>
    <div class="goal-meta">
      <span>حتى اليوم <b class="n">${fmt(b.bill_now, 2)}</b></span>
      <span>المتوقع <b class="n${over ? ' over' : ''}">${fmt(b.bill_projected, 2)}</b></span>
      ${goalJd ? `<span>الحد <b class="n">${fmt(goalJd, 2)}</b></span>` : ''}
      <span>دينار</span>
    </div>
    ${ask}${ui.editGoal ? form : ''}${emptyDelay()}`;
}

// ---------------- agent column: plan ----------------

// The agent's 7 fixed steps: a slim progress line + one sentence for the current step.
// The full list and the plan open on demand, so the page stays calm.
function planSection() {
  if (!st.goal) return '';
  const all = WW.goalSteps(st);
  const track = all.map((s, i) => `<span class="${s.state}${s.state === 'active' && i === 4 ? ' wait' : ''}"></span>`).join('');
  const curI = all.findIndex(s => s.state === 'active' || s.state === 'halt');
  const cur = all[curI];
  let now;
  if (!cur) now = '<div class="track-now"><b>كل الخطوات تمّت</b><span>تحقّق العدّاد من النتيجة.</span></div>';
  else {
    const cls = cur.state === 'halt' ? 'halt' : curI === 4 ? 'wait' : '';
    const extra = cur.state === 'halt' ? esc(cur.tag) : curI === 4 ? 'لا شيء يتغيّر قبل ردّك' : '';
    now = `<div class="track-now ${cls}"><span>الخطوة <span class="n">${curI + 1}</span> من <span class="n">7</span>:</span><b>${esc(cur.label)}</b>${extra ? `<span>· ${extra}</span>` : ''}</div>`;
  }
  const steps = all.map((s, i) => {
    const wait = s.state === 'active' && i === 4;
    const tag = s.state === 'halt' ? `<small>${esc(s.tag)}</small>` : wait ? '<small>لا شيء يتغيّر قبل ردّك</small>' : '';
    return `<li data-n="${i + 1}" class="${s.state}${wait ? ' wait' : ''}">${esc(s.label)}${tag}</li>`;
  }).join('');
  return `<div><div class="track" aria-hidden="true">${track}</div>${now}</div>
    ${planBox(`<ol class="steps">${steps}</ol>`)}`;
}

// The agent's own plan for this goal (from the LLM, or the rule-based template).
function planBox(stepsList) {
  const p = st.plan;
  const has = p && p.steps.length;
  const by = !has ? '' : p.by === 'llm' ? 'من نموذج الذكاء الاصطناعي، وراجعها حارس السياسات' : 'من القواعد، وراجعها حارس السياسات';
  const tag = i => (p.tags || [])[i] === 'T1'
    ? '<span class="tag ok">بموافقتك</span>' : '<span class="tag auto">تلقائي</span>';
  // Odd input (a question, an order, a forbidden device, an impossible %): say it where it is seen.
  const notes = has && (p.notes || []).length
    ? `<div class="box warn" role="note"><span class="box-sub">${p.notes.map(esc).join('<br>')}</span></div>` : '';
  return `${notes}<details class="plan" id="plan-details"${ui.planOpen ? ' open' : ''}>
      <summary class="plan-head"><span>${has ? `خطة الوكيل لهذا الهدف (${p.steps.length} خطوات) والمراحل السبع` : 'مراحل عمل الوكيل السبع'}</span><span>${by}</span></summary>
      ${stepsList || ''}
      ${has && p.summary ? `<div class="plan-sum">${esc(p.summary)}</div>` : ''}
      ${has ? p.steps.map((x, i) => `<div class="plan-step">${tag(i)}<span>${esc(x)}</span></div>`).join('') : ''}
    </details>`;
}

// ---------------- agent column: the request, status and alerts ----------------

// THE hero of the page: the one request that needs the user. Countdown ring, two equal buttons,
// and the rule "no reply = no action" always visible.
const RING = 2 * Math.PI * 58;
function approvalCard() {
  const p = st.pending;
  const left = Math.max(0, p.expires_in_s), frac = p.timeout_s ? left / p.timeout_s : 0;
  const mm = Math.floor(left / 60), ss = String(left % 60).padStart(2, '0');
  const dev = p.device_id && st.devices.find(d => d.id === p.device_id);
  return `<div class="ask" role="region" aria-label="طلب موافقة">
      <div class="ring" aria-label="الوقت المتبقي ${mm}:${ss}">
        <svg viewBox="0 0 132 132" aria-hidden="true"><circle class="ring-bg" cx="66" cy="66" r="58"/>
          <circle class="ring-fg" cx="66" cy="66" r="58" stroke-dasharray="${RING.toFixed(1)}" stroke-dashoffset="${(RING * (1 - frac)).toFixed(1)}"/></svg>
        <div class="ring-t"><b class="n">${mm}:${ss}</b><span>متبقٍّ</span></div>
      </div>
      <div class="ask-main">
        <span class="pill-need"><i></i>بانتظار موافقتك</span>
        <h2 class="ask-title">${esc(p.title)}</h2>
        <p class="ask-why">${esc(p.reason)}</p>
        <div class="ask-facts">
          ${dev && dev.is_on ? `<span>يسحب الآن <span class="n">${dev.est_w} W</span></span>` : ''}
          <span>توفير تقريبي <span class="n">${fmt(p.details.saving_jod_per_hour, 3)} JD</span>/ساعة <em>· تقديري</em></span>
        </div>
      </div>
      <div class="ask-side">
        <button class="btn btn-primary btn-lg" data-act="approve" data-id="${p.id}">موافقة</button>
        <button class="btn btn-quiet btn-lg" data-act="reject" data-id="${p.id}">رفض</button>
        <p class="ask-foot">إن لم تردّ خلال الوقت، لن يُنفَّذ شيء.</p>
      </div>
    </div>`;
}

// What the agent is doing when nothing waits for the user.
function statusBox() {
  const a = st.agent, last = st.last_approval;
  const dev = last && last.device_name ? last.device_name : 'الجهاز';
  let m;
  if (!st.online) m = ['red', '!', 'لا توجد قراءات', 'عادت الأجهزة إلى وضعها الطبيعي. ننتظر عودة العدّاد.'];
  else if (a.estop) m = ['stop', '■', 'الوكيل متوقف (إيقاف طارئ)', 'لن يشغّل أو يطفئ أي جهاز. الأجهزة عادت لوضعها الطبيعي.'];
  else if (a.safe_mode) m = ['warn', '!', 'الوضع الآمن', 'لن ننفّذ شيئًا حتى يعود الاتصال.'];
  else if (!st.goal) return '';
  else m = {
    analyzing: ['warn', '…', 'جارٍ التحليل', 'جهاز يعمل في غرفة فارغة.'],
    executing: ['good', '→', 'جارٍ التنفيذ', 'وصلت موافقتك، والمقبس يفصل الجهاز الآن.'],
    verified: ['good', '✓', 'تم، وتحقّق العدّاد', `أُطفئ ${dev} وأكّد العدّاد انخفاض الاستهلاك.`],
    rejected: ['', '×', 'رفضتَ الطلب، فلم يتغيّر شيء', `بقي ${dev} كما هو.`],
    expired: ['', '–', 'انتهى الوقت دون ردّ، فلم أفعل شيئًا', 'الصمت ليس موافقة.'],
  }[a.phase] || ['', '✓', 'لا طلبات الآن', 'الوكيل يراقب، ولا يوجد هدر.'];
  const restart = a.estop && (st.online || st.sensors_online)
    ? '<button class="btn btn-quiet" style="margin-inline-start:auto" data-act="estop-release">أعِد تشغيل الوكيل</button>' : '';
  return `<div class="status ${m[0]}"><span class="status-ic" aria-hidden="true">${m[1]}</span>
    <div><div class="status-t">${m[2]}</div><div class="status-s">${m[3]}</div></div>${restart}</div>`;
}

// Pump timer "45:12" from minutes on the site clock.
const mmssMin = m => `${Math.floor(m)}:${String(Math.floor((m % 1) * 60)).padStart(2, '0')}`;
const pumpOf = id => (st.pumps || []).find(p => p.id === id);

// "Forgot the pump?": stands out on purpose (dark card, amber frame, a timer that turns red past
// the usual time). "أطفئها؟" only creates an approval request.
function pumpAlertCard(a) {
  const p = pumpOf(a.device_id);
  if (!p || p.running_min == null) return '';
  const lim = Math.max(p.limit_min, p.running_min);
  const R = 2 * Math.PI * 50;
  const usualFrac = Math.min(1, p.usual_min / lim), runFrac = Math.min(1, p.running_min / Math.max(lim, 1));
  return `<div class="pump-al" role="alert">
      <div class="pump-ring" aria-hidden="true">
        <svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="50" class="pr-bg"/>
          <circle cx="60" cy="60" r="50" class="pr-over" stroke-dasharray="${(R * runFrac).toFixed(1)} ${R.toFixed(1)}"/>
          <circle cx="60" cy="60" r="50" class="pr-usual" stroke-dasharray="${(R * Math.min(usualFrac, runFrac)).toFixed(1)} ${R.toFixed(1)}"/></svg>
        <div class="pr-t"><b class="n">${mmssMin(p.running_min)}</b><span>تعمل منذ</span></div>
      </div>
      <div class="pump-main">
        <span class="pump-tag"><i></i>تعمل أطول من المعتاد</span>
        <h2>${esc(a.title)}</h2>
        <p>${esc(p.name)} تعمل منذ <b class="n">${Math.floor(p.running_min)}</b> دقيقة، وعادةً تأخذ <b class="n">${p.usual_min}</b>${p.usual_learned ? ' (من التشغيلات السابقة)' : ''}. قد يكون الخزان ممتلئًا.</p>
        <div class="pump-key"><span><i style="background:#7CC4FF"></i>المعتاد <span class="n">${p.usual_min} min</span></span>
          <span><i style="background:#FF9C8A"></i>زيادة <span class="n">${Math.max(0, Math.round(p.running_min - p.usual_min))} min</span></span>
          <span class="n">${p.watts} W</span></div>
      </div>
      <div class="pump-side">
        ${a.can_act ? `<button class="btn btn-lg pump-off" data-act="alert-act" data-id="${a.id}">أطفئها؟</button>` : ''}
        <button class="btn btn-lg pump-leave" data-act="alert-dismiss" data-id="${a.id}">اتركها</button>
        <p>«أطفئها؟» يرسل طلب موافقة فقط.</p>
      </div>
    </div>`;
}

function approveSection() {
  const al = st.alerts || { items: [] };
  const active = al.items.filter(a => a.active);
  const bigPump = a => a.kind === 'pump_long' && a.active && !a.user_state;
  const rows = al.items.filter(a => !bigPump(a)).slice(0, 4).map(a => {
    const off = !a.active || a.user_state;
    const status = !a.active ? 'انتهى' : a.user_state === 'acted' ? 'أُرسل طلب موافقة' : a.user_state === 'dismissed' ? 'تم التجاهل' : '';
    const lv = { danger: 'danger', warn: 'warn' }[a.level] || 'info';
    const acts = [
      status ? `<span class="hint">${status}</span>` : '',
      a.can_act ? `<button class="btn btn-primary btn-sm" data-act="alert-act" data-id="${a.id}">أطفئه؟</button>` : '',
      a.active && !a.user_state ? `<button class="btn btn-quiet btn-sm" data-act="alert-dismiss" data-id="${a.id}">تجاهل</button>` : '',
    ].join('');
    return `<div class="al ${lv}${off ? ' off' : ''}">
      <div class="al-main"><div class="al-title">${esc(a.title)}</div><div class="al-body">${esc(a.body)} <span class="al-time n">${esc(a.clock)}</span></div></div>
      ${acts.trim() ? `<div class="al-act">${acts}</div>` : ''}
    </div>`;
  }).join('');
  const perm = ('Notification' in window) && Notification.permission === 'default'
    ? '<button class="btn-link" data-act="alert-perm">فعّل إشعارات المتصفح</button>' : '';
  const top = st.pending ? approvalCard() : statusBox();
  // An unanswered pump warning gets its own big card, above the list.
  const pumpAl = al.items.find(a => a.kind === 'pump_long' && a.active && !a.user_state);
  const pumpHtml = pumpAl ? pumpAlertCard(pumpAl) : '';
  const alerts = rows ? `<div class="alerts"><div class="alerts-h"><span>التنبيهات${active.length ? ` (<span class="n">${active.length}</span>)` : ''}</span>${perm}</div>${rows}</div>` : '';
  return top + pumpHtml + alerts;
}

// New warnings: a toast on the page, and a browser notification when allowed
// (browsers allow it on localhost or https; the phone app uses its own notifications).
let lastAlertId = null;
function notifyNewAlerts() {
  const al = st.alerts;
  if (!al) return;
  if (lastAlertId === null) { lastAlertId = al.last_id; return; }   // not for old ones on page load
  const fresh = al.items.filter(a => a.id > lastAlertId && a.active).reverse();
  lastAlertId = Math.max(lastAlertId, al.last_id);
  for (const a of fresh) {
    toast(`${a.title} · ${a.body}`);
    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification('WattWise · ' + a.title, { body: a.body, tag: 'ww-alert-' + a.id, icon: 'icon.svg' }); } catch (e) { /* not supported here */ }
    }
  }
}

// ---------------- savings (side of the chart) ----------------

// AI layer 2: expected load for this hour and the next 5, plus our measured accuracy.
function forecastBlock() {
  const f = st.forecast;
  if (!f) return '';
  const max = Math.max(...f.steps.map(x => x.power_w), 1);
  const bars = f.steps.map(x => `<div><span>${fmt(x.power_w / 1000, 1)}</span>
      <i class="${x.method === 'now' ? 'now' : ''}" style="height:${Math.max(3, x.power_w / max * 36).toFixed(0)}px"></i><span>${x.hour}</span></div>`).join('');
  const a = f.accuracy;
  const acc = a.hours ? `الخطأ ≈ ${fmt(a.mean_err_pct, 0)}% في آخر ${a.hours} ساعة` : 'تُقاس الدقة بعد أول ساعة كاملة';
  return `<div style="display:flex;flex-direction:column;gap:6px">
      <div class="lbl"><span class="sub-h"><span class="ai-chip">AI</span> التوقّع للساعات القادمة (kW) · تقديري</span><span><span class="n">${fmt(f.kwh, 1)}</span> ك.و.س ≈ <span class="n">${fmt(f.jod, 2)}</span> دينار</span></div>
      <div class="fc">${bars}</div>
      <div class="note">${acc}</div>
    </div>`;
}

function bill() {
  const b = st.bill, s = st.savings, m = st.mv;
  const goalJd = st.goal && st.goal.bill_target_jd;
  const projColor = goalJd && b.bill_projected > goalJd ? 'var(--warn)' : 'var(--acc)';
  const segs = b.segments.map((t, i) => `<div class="${i ? 'hot' : ''}" style="width:${t.width_pct}%"></div>`).join('');
  const segLabels = b.segments.map(t => `<span style="width:${t.width_pct}%">${t.fils}</span>`).join('');
  const opts = b.types.map(o => `<button data-act="tariff" data-type="${o.key}" class="${b.type === o.key ? 'sel' : ''}">${esc(o.label)}</button>`).join('');
  const mv = m ? `<div class="note">قياس التوفير (M&amp;V): ${esc(m.message_ar)}${m.model ? ` · <span class="n">CV(RMSE) ${fmt(m.model.cv_rmse_pct, 1)}%</span>` : ''}</div>` : '';
  return `<div class="bill">
    <div class="saved">
      <div class="saved-k">الموفَّر المُقاس</div>
      <div class="saved-v">${fmt(s.jod, 3)}<small>JD</small></div>
      <ul class="facts">
        <li><span>طاقة</span><span class="n">${fmt(s.kwh, 2)} kWh</span></li>
        ${s.co2_kg === null ? '' : `<li><span>انبعاثات متجنَّبة</span><span class="n">${fmt(s.co2_kg, 2)} kg CO₂</span></li>`}
      </ul>
      ${mv}
    </div>
    <div class="lbl" style="margin-top:4px"><span class="sub-h">شرائح التعرفة (فلس لكل ك.و.س)</span><div class="seg">${opts}</div></div>
    <div>
      <div class="tiers">
        <div class="tiers-bar">${segs}</div>
        <div class="tiers-mark" style="right:${b.now_pos}%;background:var(--text)"></div>
        <div class="tiers-mark" style="right:${b.proj_pos}%;background:${projColor}"></div>
      </div>
      <div class="tiers-labels">${segLabels}</div>
      <div class="key" style="margin-top:4px">
        <span><i style="width:2px;background:var(--text)"></i>الآن</span>
        <span><i style="width:2px;background:${projColor}"></i>متوقّع آخر الشهر <span class="n">${fmt(b.projected_kwh)}</span> ك.و.س</span>
      </div>
    </div>
    <div class="note" style="color:var(--sub)">${esc(b.message)}</div>
    ${forecastBlock()}
  </div>`;
}

// ---------------- the house as a floor plan ----------------

function devicesSection() {
  const onCount = st.devices.filter(d => d.is_on).length;
  const confirmDev = st.devices.find(d => d.id === ui.confirmId);
  const confirm = confirmDev ? `<div class="box warn" style="margin-bottom:12px">
      <span class="box-title">هل تريد إطفاء ${esc(confirmDev.name)} فعلًا؟</span>
      <span class="box-sub">سينقطع تطبيق الموافقة، ولن ينفّذ الوكيل أي إجراء حتى يعود الاتصال.</span>
      <div style="display:flex;gap:8px;margin-top:6px">
        <button class="btn btn-quiet btn-sm" data-act="confirm-cancel">لا، اتركه</button>
        <button class="btn btn-danger btn-sm" data-act="confirm-off" data-id="${esc(confirmDev.id)}">أطفئه</button>
      </div></div>` : '';
  const learning = st.learn ? '<div class="box" style="margin-bottom:12px">تجري إضافة جهاز من الهاتف.</div>' : '';
  const contact = WW.site === 'lab' ? 'الباب' : 'الشباك';
  // Rooms with waste first, then busy rooms, so the story reads from the top.
  const order = [...st.rooms].sort((a, b) => (b.waste - a.waste) || (b.power_w - a.power_w));
  const rooms = order.map(r => {
    const devs = st.devices.filter(d => d.room === r.id).map(d => deviceChip(d, r)).join('');
    const empty = r.occupied === false;
    const meta = [
      r.occupied === null ? '' : empty ? '<span class="empty-t">فارغة</span>' : '<span>مشغولة</span>',
      r.temp_c == null ? '' : `<span class="n">${fmt(r.temp_c, 1)} °C</span>`,
      r.window_open === null ? '' : `<span>${contact} ${r.window_open ? 'مفتوح' : 'مغلق'} (محاكى)</span>`,
    ].join('');
    return `<div class="rm${r.waste ? ' waste' : empty ? ' empty' : ''}">
        <div class="rm-h"><span class="rm-n">${esc(r.name)}</span><span class="rm-w n">${r.power_w}<small>W</small></span></div>
        <div class="rm-s">${meta}</div>
        <div class="devs">${devs || '<span class="hint">لا توجد أجهزة</span>'}</div>
      </div>`;
  });
  return `
    <div class="sec-h">
      <h2>الغرف <span class="hint">· يعمل <span class="n">${onCount}</span> من <span class="n">${st.devices.length}</span> أجهزة</span></h2>
      <div class="sec-tools">
        <div class="key">
          <span><i class="k-occ"></i>مشغولة</span><span><i class="k-empty"></i>فارغة</span><span><i class="k-waste"></i>فيها هدر</span>
        </div>
        <button class="btn btn-quiet btn-sm" data-act="open-plug">+ مقبس ذكي</button>
        <button class="btn btn-quiet btn-sm" data-act="open-wiz">+ جهاز عبر العدّاد</button>
      </div>
    </div>
    ${learning}${WW.swapCard(st)}${WW.identify(st)}${confirm}${commandBar()}
    <div class="rooms">${rooms.join('')}</div>`;
}

const LOCK_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" role="img" aria-label="محمي"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';

// One device as a row with a switch inside its room. Click to turn it on or off.
function deviceChip(d, room) {
  const on = d.is_on, locked = d.tier === 'T2';
  const waiting = st.pending && st.pending.device_id === d.id;
  // "مكيّف غرفة النوم" inside the bedroom box reads better as just "مكيّف".
  const short = d.name.endsWith(' ' + room.name) ? d.name.slice(0, -room.name.length - 1) : d.name;
  const pp = d.kind === 'pump' && on && pumpOf(d.id);
  const sub = [
    waiting ? 'بانتظار موافقتك' : '',
    pp ? `تعمل منذ ${mmssMin(pp.running_min || 0)} · المعتاد ${pp.usual_min} د` : '',
    d.agent_off ? 'أطفأه الوكيل بموافقتك' : '',
    d.sensitive && !locked ? 'إطفاؤه يقطع تطبيق الموافقة' : '',
    d.no_relay ? 'بدون ريلاي: باليد' : !d.allow && !locked ? 'يدوي فقط' : '',
    d.added && !d.signature_measured ? 'واط تقديري' : '',
    d.plug ? `مقبس ذكي ${d.plug.online ? 'متصل' : 'غير متصل'}` : '',
    d.added ? 'جديد' : '',
  ].filter(Boolean).join(' · ');
  const w = on ? ` · <b class="n">${d.est_w} W</b>` : '';
  if (locked) return `<div class="d lock on" title="${esc(d.name)}: محمي، يعمل دائمًا">
      <span class="d-name">${esc(short)}${w}<small>محمي، يعمل دائمًا</small></span>${LOCK_SVG}</div>`;
  const cls = `d${on ? ' on' : ''}${d.agent_off ? ' agent' : ''}${waiting ? ' need' : ''}${pp && pp.over ? ' need' : ''}`;
  return `<button class="${cls}" role="switch" aria-checked="${on}" data-act="toggle" data-id="${esc(d.id)}" aria-label="${esc(d.name)}">
      <span class="d-name">${esc(short)}${w}${sub ? `<small>${esc(sub)}</small>` : ''}</span><span class="sw" aria-hidden="true"></span></button>`;
}

// Typed or spoken orders. The server understands them, the Policy Guard checks each
// action, and NOTHING runs until the user presses "yes".
const micOk = !!(window.SpeechRecognition || window.webkitSpeechRecognition);
function commandBar() {
  const c = ui.cmd, r = c.res;
  let result = '';
  if (r) {
    const items = r.items.map(i => `<div class="plan-step"><span class="tag ${i.ok ? 'auto' : 'no'}">${i.ok ? 'مسموح' : 'ممنوع'}</span>
        <span>${esc(i.label)} <span class="hint">${esc(i.why)}</span></span></div>`).join('');
    const canRun = r.items.some(i => i.ok);
    result = `<div class="cmd-res">
        <span>${esc(r.clarify || r.reply)}</span>${items}
        <div style="display:flex;gap:8px">
          ${canRun ? '<button class="btn btn-primary btn-sm" data-act="cmd-run">نعم، نفّذ</button>' : ''}
          <button class="btn btn-quiet btn-sm" data-act="cmd-cancel">لا</button>
        </div></div>`;
  }
  return `<div class="cmd-box">
      <div class="cmd-row">
        <input class="field grow" id="cmd-text" value="${esc(c.text)}" aria-label="اكتب أمرك للوكيل"
          placeholder="أمر سريع، مثلًا: أطفئ مكيّف غرفة النوم بعد نصف ساعة">
        ${micOk ? `<button class="mic${ui.listening ? ' on' : ''}" data-act="cmd-mic" aria-label="${ui.listening ? 'أستمع إليك، اضغط للإيقاف' : 'تحدّث'}">${ui.listening ? 'أستمع…' : 'تحدّث'}</button>` : ''}
        <button class="btn btn-quiet" style="height:42px" data-act="cmd-parse">${c.busy ? 'جارٍ الفهم…' : 'أرسل'}</button>
      </div>${result}
      ${c.msg ? `<span style="color:var(--acc)">${esc(c.msg)}</span>` : ''}
    </div>`;
}

let recog = null;
function listen() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return;
  if (recog) { try { recog.stop(); } catch (e) { /* already stopped */ } return; }
  recog = new SR();
  recog.lang = 'ar-JO'; recog.interimResults = false; recog.maxAlternatives = 1;
  recog.onresult = e => { ui.cmd.text = e.results[0][0].transcript; parseCommand(); };
  recog.onerror = e => toast(WW.micError(e));
  recog.onend = () => { recog = null; ui.listening = false; renderAll(); };
  ui.listening = true; renderAll();
  try { recog.start(); } catch (e) { recog = null; ui.listening = false; }
}

async function parseCommand() {
  const text = ui.cmd.text.trim();
  if (!text || ui.cmd.busy) return;
  ui.cmd.busy = true; ui.cmd.msg = ''; renderAll();
  try { ui.cmd.res = await WW.post('/command/parse', { text }); } catch (e) { toast(e.message); }
  ui.cmd.busy = false; renderAll();
}

// ---------------- extra tools (collapsed) ----------------

// Timers and daily schedules (on/off only), and the smart water-heater schedule.
const estText = e => e ? `≈ ${fmt(e.kwh, 1)} ك.و.س/يوم · ≈ ${fmt(e.jod, 2)} دينار/يوم (تقديري)` : '';

function heaterPanel() {
  const h = ui.heater, hr = h.res;
  const hasHeater = st.devices.some(d => d.kind === 'heater' && d.tier === 'T1' && !d.sensitive);
  if (!hasHeater) return '';
  const proposal = !hr ? '' : `<div style="display:flex;flex-direction:column;gap:8px">
      <span>${esc(hr.reply)}</span>
      ${hr.items.map(i => `<div class="sub-box"><span class="n" dir="ltr">${esc(i.on_time)} → ${esc(i.off_time)}</span>
        <span>${esc(i.why)}</span><span class="note">${estText(i.estimate)}</span></div>`).join('')}
      <span class="hint">المجموع ≈ ${fmt(hr.total.kwh, 1)} ك.و.س يوميًا ≈ ${fmt(hr.total.jod, 2)} دينار (تقديري)</span>
      <div style="display:flex;gap:8px">
        ${hr.items.length ? '<button class="btn btn-primary btn-sm" data-act="heater-apply">نعم، اعتمده</button>' : ''}
        <button class="btn btn-quiet btn-sm" data-act="heater-cancel">لا</button>
      </div></div>`;
  return `<div class="panel">
      <span class="panel-title">سخّان الماء</span>
      <input class="field" id="heater-hint" value="${esc(h.hint)}" aria-label="متى تستحمّون؟" placeholder="متى تستحمّون؟ مثلًا: الصباح ٦:٣٠ والمساء ٩">
      <button class="btn btn-quiet" data-act="heater-suggest">${h.busy ? 'جارٍ التخطيط…' : 'اقترح جدولًا للسخّان'}</button>
      ${proposal}
      ${h.msg ? `<span style="color:var(--acc)">${esc(h.msg)}</span>` : ''}
    </div>`;
}

// Smart water pump planner: when the water arrives -> a weekly pumping window (estimated cost).
const DAYS_AR = ['أحد', 'اثنين', 'ثلاثاء', 'أربعاء', 'خميس', 'جمعة', 'سبت'];
function pumpPanel() {
  const p = (st.pumps || [])[0];
  if (!p) return '';
  const u = ui.pump, r = u.res;
  if (!u.init) { u.init = true; u.days = p.days ? p.days.split('').map(Number) : [2, 5]; u.part = p.part || 'morning'; u.max = p.max_min; }
  const days = DAYS_AR.map((n, i) => `<button class="chip${u.days.includes(i) ? ' sel' : ''}" data-act="pump-day" data-i="${i}" aria-pressed="${u.days.includes(i)}">${n}</button>`).join('');
  const parts = [['morning', 'صباحًا'], ['noon', 'ظهرًا'], ['evening', 'مساءً']].map(([k, l]) =>
    `<button class="chip${u.part === k ? ' sel' : ''}" data-act="pump-part" data-k="${k}" aria-pressed="${u.part === k}">${l}</button>`).join('');
  const plan = !r ? '' : `<div class="sub-box" style="gap:6px">
      <b style="color:var(--ink)">${esc(r.days_text)} · <span class="n">${r.on_time}–${r.off_time}</span> (<span class="n">${r.run_min}</span> دقيقة)</b>
      <span>${esc(r.why)}</span>
      <span>التكلفة أسبوعيًا <b class="n">≈ ${fmt(r.estimate_week.jod, 2)} JD</b> · <span class="n">≈ ${fmt(r.estimate_week.kwh, 1)} kWh</span> <span class="hint">تقديري، غير مُقاس</span></span>
      <span style="color:var(--good)">راجعه حارس السياسات: ${esc(r.guard)}</span>
      <div style="display:flex;gap:8px;margin-top:4px"><button class="btn btn-primary btn-sm" data-act="pump-apply">نعم، طبِّقه</button><button class="btn btn-quiet btn-sm" data-act="pump-cancel">لا</button></div>
    </div>`;
  return `<div class="panel">
      <span class="panel-title">مضخة خزان السطح</span>
      <span class="hint">متى يصل الماء عادةً؟</span>
      <div style="display:flex;flex-wrap:wrap;gap:6px">${days}</div>
      <div style="display:flex;flex-wrap:wrap;gap:6px">${parts}</div>
      <label style="display:flex;align-items:center;gap:10px;font-size:14px">أقصى مدة تشغيل للجلسة
        <input class="field n" id="pump-max" type="number" min="5" max="60" value="${esc(u.max)}" style="width:90px;height:40px;text-align:center"> دقيقة</label>
      <button class="btn btn-quiet" data-act="pump-suggest">${u.busy ? 'جارٍ التخطيط…' : 'اقترح جدول ضخّ'}</button>
      ${plan}
      ${u.msg ? `<span style="color:var(--good)">${esc(u.msg)}</span>` : ''}
    </div>`;
}

function schedSection() {
  const heater = WWSched.state.site === WW.site ? heaterPanel() + pumpPanel() : '';
  return `${WWSched.render({ theme: 'light', layout: 'side' })}
    ${heater ? `<div class="panels" style="margin-top:12px">${heater}</div>` : ''}
`;
}

// Teach mode: the AI learns the room's appliances from the meter and asks the user.
function teachSection() {
  const t = st.teach || { messages: [], fingerprints: [], unknown: [] };
  const s = t.session;
  if (!ui.teach.room || !st.rooms.some(r => r.id === ui.teach.room)) ui.teach.room = st.rooms[0] && st.rooms[0].id;
  const room = s ? s.room : ui.teach.room;
  const chips = st.rooms.map(r => `<button class="chip ${r.id === room ? 'sel' : ''}" data-act="teach-room" data-id="${esc(r.id)}"${s ? ' disabled' : ''}>${esc(r.name)}</button>`).join('');
  const status = !s ? 'اختر الغرفة واضغط «علّمني».'
    : s.status === 'listening' ? `أستمع إلى العدّاد في ${esc(s.room_name)}… (${s.candidates} جهاز حتى الآن)`
      : s.status === 'asking' ? 'بانتظار تأكيدك أو تصحيحك.' : 'بانتظار موافقتك على الحفظ.';
  const buttons = !s
    ? '<button class="btn btn-primary btn-sm" data-act="teach-start">علّمني أجهزة هذه الغرفة</button>'
    : `${s.status === 'listening' ? '<button class="btn btn-primary btn-sm" data-act="teach-done">انتهيت</button>' : ''}
       <button class="btn btn-quiet btn-sm" data-act="teach-cancel">إيقاف دون حفظ</button>`;
  const msgs = t.messages.map(m => `<div class="msg ${m.role === 'ai' ? 'ai' : 'me'}">${esc(m.text)}</div>`).join('')
    || '<div class="hint">لا توجد محادثة بعد.</div>';
  const quick = t.waiting_for === 'teach_confirm' ? ['صحيح'] : ['teach_save', 'label_save'].includes(t.waiting_for) ? ['احفظ', 'لا'] : t.waiting_for === 'label' ? ['تجاهل'] : [];
  const fps = t.fingerprints.map(f => `
    <div class="dev">
      <div class="dev-main"><span class="dev-name">${esc(f.name)}</span><span class="dev-sub">${esc(f.room_name)}</span></div>
      <span class="dev-w" dir="ltr">${fmt(f.watts, 0)} W${f.pf != null ? ' · PF ' + fmt(f.pf, 2) : ''}</span>
      <button class="btn btn-quiet btn-sm" data-act="fp-del" data-id="${f.id}" title="احذف البصمة" aria-label="احذف البصمة">×</button>
    </div>`).join('') || '<div class="hint">لا توجد بصمات محفوظة. لا تُحفظ البصمة إلا بموافقتك.</div>';
  const unk = t.unknown.length ? `<span class="pill" style="background:var(--warn-soft);color:var(--warn)">${t.unknown.length} جهاز مجهول</span>` : '';
  return `
    <div class="panels">
      <div class="panel" style="flex:1 1 260px">
        <span class="panel-title">الغرفة ${unk}</span>
        <div style="display:flex;flex-wrap:wrap;gap:6px">${chips}</div>
        <div class="hint">${status}</div>
        <div style="display:flex;flex-wrap:wrap;gap:8px">${buttons}</div>
        <span class="panel-title" style="margin-top:6px">البصمات المحفوظة</span>
        <div>${fps}</div>
      </div>
      <div class="panel" style="flex:2 1 380px">
        <span class="panel-title">المحادثة</span>
        <div id="teach-chat" class="chat">${msgs}</div>
        <div style="display:flex;flex-wrap:wrap;gap:6px">${quick.map(q => `<button class="chip" data-act="teach-quick" data-text="${esc(q)}">${esc(q)}</button>`).join('')}</div>
        <div style="display:flex;gap:8px">
          <input class="field grow" id="teach-text" placeholder="اكتب ردّك… مثلًا: الأول لابتوب، الثاني مصباح المكتب" value="${esc(ui.teach.text)}">
          <button class="btn btn-quiet" style="height:42px" data-act="teach-send">${ui.teach.busy ? '…' : 'إرسال'}</button>
        </div>
      </div>
    </div>
`;
}

async function teachSay(text) {
  text = (text || '').trim();
  if (!text || ui.teach.busy) return;
  ui.teach.busy = true; renderAll();
  try {
    await WW.post('/teach/say', { text });
    ui.teach.text = '';
    const el = $('teach-text'); if (el) el.value = '';
  } catch (e) { toast(e.message); }
  ui.teach.busy = false;
  refresh();
}

// "Why is my bill like this?" and the weekly report. Numbers come from the code.
function analystSection() {
  const w = ui.why.res, rep = ui.rep;
  const why = !w ? '' : `<div style="display:flex;flex-direction:column;gap:8px">
      <div>${esc(w.headline)}</div>
      ${w.causes.map(c => `<div class="sub-box"><span>${esc(c.what)}</span><span class="note">${esc(c.evidence)}</span></div>`).join('')}
      <div style="color:var(--acc)">${esc(w.action)}</div>
      <div class="note">${esc(w.note)}</div></div>`;
  const report = !rep.text ? '' : `<div class="report-text">${esc(rep.text)}</div>
      <div style="display:flex;flex-wrap:wrap;gap:8px">
        <a class="btn btn-quiet btn-sm" href="/api/sites/${WW.site}/weekly.txt" download>تنزيل الملف</a>
        <a class="btn btn-quiet btn-sm" href="/api/sites/${WW.site}/report" target="_blank" rel="noopener">تقرير التوفير للطباعة</a>
      </div>`;
  return `
    <div class="panels">
      <div class="panel">
        <span class="panel-title">لماذا الفاتورة بهذا المبلغ؟</span>
        <button class="btn btn-quiet" style="align-self:flex-start" data-act="why">${ui.why.busy ? 'جارٍ التحليل…' : w ? 'أعد التحليل' : 'حلّل'}</button>
        ${why}
      </div>
      <div class="panel">${billPanel()}</div>
      <div class="panel">
        <span class="panel-title">التقرير الأسبوعي</span>
        <button class="btn btn-quiet" style="align-self:flex-start" data-act="report">${rep.busy ? 'جارٍ التجهيز…' : rep.text ? 'جهّز تقريرًا جديدًا' : 'جهّز التقرير'}</button>
        ${report}
      </div>
    </div>
`;
}

// Bill photo: Claude reads it (when there is a key), the code checks it. Or type 3 numbers by hand.
function billPanel() {
  const b = ui.bill, r = b.res, noPhoto = b.status && !b.status.photo;
  const bn = r && r.bill;
  const nums = !bn ? '' : [
    bn.kwh != null && `${fmt(bn.kwh, 0)} ك.و.س`, bn.days && `${bn.days} يوم`,
    bn.amount_jod != null && `${fmt(bn.amount_jod, 2)} دينار`,
    bn.period_from && bn.period_to && `${bn.period_from} ← ${bn.period_to}`,
  ].filter(Boolean).map(x => `<span class="pill">${esc(x)}</span>`).join('');
  const result = !r ? '' : `<div style="display:flex;flex-direction:column;gap:8px">
      <div style="display:flex;flex-wrap:wrap;gap:6px">${nums}</div>
      ${r.explanation.map(x => `<div>${esc(x)}</div>`).join('')}
      ${r.checks.map(x => `<div class="sub-box">${esc(x)}</div>`).join('')}
      ${r.ideas.map(x => `<div style="color:var(--acc)">• ${esc(x)}</div>`).join('')}
      <div class="note">${esc(r.note)}</div></div>`;
  const manual = !(b.manual || noPhoto) ? '' : `<div style="display:flex;flex-wrap:wrap;gap:8px">
      <input class="field" style="flex:1 1 90px" id="bill-kwh" inputmode="decimal" value="${esc(b.kwh)}" placeholder="ك.و.س" aria-label="الاستهلاك بالكيلوواط ساعة">
      <input class="field" style="flex:1 1 90px" id="bill-days" inputmode="numeric" value="${esc(b.days)}" placeholder="عدد الأيام" aria-label="عدد أيام الفاتورة">
      <input class="field" style="flex:1 1 90px" id="bill-amount" inputmode="decimal" value="${esc(b.amount)}" placeholder="المبلغ (دينار)" aria-label="مبلغ الفاتورة بالدينار">
      <button class="btn btn-primary" style="height:42px" data-act="bill-manual">حلّل الأرقام</button></div>`;
  return `
    <span class="panel-title">حلّل فاتورتك</span>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <label class="btn btn-quiet btn-sm" style="${noPhoto ? 'opacity:.5;pointer-events:none' : ''}">
        ${b.busy ? 'جارٍ القراءة…' : 'ارفع صورة أو PDF'}<input id="bill-file" type="file" accept="image/*,application/pdf" hidden></label>
      <button class="btn btn-quiet btn-sm" data-act="bill-toggle-manual">أدخل الأرقام يدويًا</button>
    </div>
    ${noPhoto ? `<div class="note" style="color:var(--warn)">${esc(b.status.reason_ar)}</div>` : ''}
    ${b.msg ? `<div class="note" style="color:var(--warn)">${esc(b.msg)}</div>` : ''}
    ${manual}${result}
`;
}

async function billSend(promise) {
  ui.bill.busy = true; ui.bill.msg = ''; renderAll();
  try {
    const r = await promise;
    if (r.needs_manual) { ui.bill.manual = true; ui.bill.msg = r.message; }
    else ui.bill.res = r;
  } catch (e) { ui.bill.msg = e.message; }
  ui.bill.busy = false; renderAll();
}

// ---------------- decision log (agent column) ----------------

function auditLog() {
  const color = t => ({ T1: 'var(--warn)', STOP: 'var(--red)', OK: 'var(--acc)', MANUAL: 'var(--info)', SCHED: 'var(--info)', T2: 'var(--red)' }[t] || 'var(--muted)');
  const tierLabel = t => ({ MANUAL: 'يدوي', SCHED: 'جدول', OK: 'تم', STOP: 'إيقاف', T0: 'تلقائي', T1: 'موافقة', T2: 'ممنوع' }[t] || t);
  const list = ui.logAll ? st.log : st.log.slice(0, 6);
  const rows = list.map(e => `
    <div class="row">
      <span class="row-time">${esc(e.clock)}</span>
      <span class="row-body"><span class="log-tier" style="color:${color(e.tier)}">${esc(tierLabel(e.tier))}</span>${esc(e.message)}</span>
    </div>`).join('') || '<div class="hint">لا توجد قرارات بعد.</div>';
  const more = st.log.length > 6 ? `<button class="btn-link" data-act="log-all">${ui.logAll ? 'اعرض أقل' : `الكل (${st.log.length})`}</button>` : '';
  return `<div class="sec-h" style="margin-bottom:6px"><h2>سجلّ القرارات</h2>${more}</div>
    <div class="rows">${rows}</div>`;
}

// ---------------- chart (Chart.js) ----------------

function updateChart() {
  const labels = st.history.map(h => h.t);
  const actual = st.history.map(h => h.power_w);
  const base = st.history.map(h => h.baseline_w);
  if (!chart) {
    const mono = { family: "'IBM Plex Sans Arabic', sans-serif", size: 11 };
    chart = new Chart($('chart'), {
      type: 'line',
      data: {
        labels,
        datasets: [
          { label: 'الفعلي', data: actual, borderColor: '#0B0B0F', borderWidth: 2.5, pointRadius: 0, tension: 0.25, fill: false },
          // The area between "without agent" and "actual" is the saving (only where the baseline is higher).
          { label: 'دون الوكيل', data: base, borderColor: '#A3A3AD', borderDash: [6, 5], borderWidth: 1.5, pointRadius: 0, tension: 0.25,
            fill: { target: 0, above: 'rgba(21,128,61,0.14)', below: 'rgba(0,0,0,0)' } },
        ],
      },
      options: {
        animation: false, maintainAspectRatio: false, responsive: true,
        plugins: { legend: { display: false }, tooltip: { rtl: true } },
        scales: {
          x: { ticks: { color: '#64646E', maxTicksLimit: 6, font: mono }, grid: { display: false }, border: { color: '#E6E6EC' } },
          y: { beginAtZero: true, ticks: { color: '#64646E', font: mono, maxTicksLimit: 5, callback: v => scale.unit === 'kW' ? (v / 1000).toFixed(1) : v },
               grid: { color: '#EFEFF3' }, border: { display: false } },
        },
      },
    });
  } else {
    chart.data.labels = labels;
    chart.data.datasets[0].data = actual;
    chart.data.datasets[1].data = base;
    chart.update('none');
  }
}

// ---------------- main loop ----------------

function renderAll() {
  WW.render($('sites'), sitesNav());
  WW.render($('agent-status'), agentStatus());
  WW.render($('head'), head());
  $('nav-badge').textContent = st.pending ? '1' : '';
  document.title = (st.pending ? '(1) ' : '') + 'WattWise · الرئيسية';
  $('demo').hidden = !isSim();
  if (isSim() && (!document.activeElement || document.activeElement.id !== 'scenario-pick')) WW.render($('demo'), demoBar());
  WW.render($('kpis'), kpis());
  WW.render($('anomaly'), anomalyBox());
  WW.render($('goal'), goal());
  WW.render($('plan'), planSection());
  WW.render($('approve'), approveSection());
  notifyNewAlerts();
  WW.render($('bill'), bill());
  WW.render($('devices'), devicesSection());
  // The collapsed tools are only rendered while open (less work every second).
  if ($('more-teach').open) {
    WW.render($('teach'), teachSection());
    const last = (st.teach && st.teach.messages.length) ? st.teach.messages[st.teach.messages.length - 1].id : 0;
    if (last !== ui.teach.lastMsg) { ui.teach.lastMsg = last; const c = $('teach-chat'); if (c) c.scrollTop = c.scrollHeight; }
  }
  if ($('more-sched').open) WW.render($('sched'), schedSection());
  if ($('more-analyst').open) WW.render($('analyst'), analystSection());
  WW.render($('log'), auditLog());
  $('meter-clock').textContent = st.clock + (isSim() ? ' · محاكي ×60' : '');
  $('phone-clock').textContent = st.clock;
  $('chart-unit').textContent = `(${unitAr})`;
  updateChart();
}

// If the laptop server stops answering, say it plainly (the numbers on screen are then old).
let fails = 0;
function lostBanner(show) {
  let el = $('lost');
  if (!el) { el = document.createElement('div'); el.id = 'lost'; el.className = 'lost'; el.setAttribute('role', 'alert');
    el.textContent = 'انقطع الاتصال بالخادم. الأرقام قديمة، نعيد المحاولة…'; document.body.appendChild(el); }
  el.hidden = !show;
}
async function refresh() {
  try {
    st = await WW.getState();
    fails = 0; lostBanner(false);
    $('loading').hidden = true;
    WWSched.sync(st);
    renderAll();
  } catch (e) {
    console.error(e);
    if (++fails >= 3) lostBanner(true);
  }
}

async function act(fn) {
  try { await fn(); } catch (e) { toast(e.message); }
  refresh();
}

WW.onAction({
  onError: e => toast(e.message),
  ...WWSched.actions,
  scenario: d => act(() => WW.post('/scenario', { name: d.name })),
  reset: () => act(() => WW.post('/reset')),
  estop: () => act(() => WW.post('/estop')),
  'estop-release': () => act(() => WW.post('/estop/release')),
  phone: () => openPhone(),
  'nav-toggle': (d, el) => { const o = document.querySelector('.side').classList.toggle('open'); el.setAttribute('aria-expanded', o); },
  approve: d => act(() => WW.post(`/approvals/${d.id}/approve`)),
  reject: d => act(() => WW.post(`/approvals/${d.id}/reject`)),
  'log-all': () => { ui.logAll = !ui.logAll; renderAll(); },
  'goal-edit': () => { ui.editGoal = !ui.editGoal; ui.cancelGoal = false; renderAll(); },
  'goal-cancel-ask': () => { ui.cancelGoal = true; ui.editGoal = false; renderAll(); },
  'goal-cancel-no': () => { ui.cancelGoal = false; renderAll(); },
  'goal-cancel': () => { ui.cancelGoal = false; return act(() => WW.post('/goal/cancel')); },
  'set-goal': () => act(() => {
    const text = $('goal-text').value.trim();
    ui.goalText = text;
    ui.editGoal = false;
    return WW.post('/goal', { text });   // the server reads the bill target from the words
  }),
  'teach-room': d => { ui.teach.room = d.id; renderAll(); },
  'teach-start': () => act(() => WW.post('/teach/start', { room: ui.teach.room })),
  'teach-done': () => act(() => WW.post('/teach/done')),
  'teach-cancel': () => act(() => WW.post('/teach/cancel')),
  'teach-send': () => teachSay(ui.teach.text),
  'teach-quick': d => teachSay(d.text),
  'fp-del': d => act(() => WW.api('DELETE', `/api/sites/${WW.site}/fingerprints/${d.id}`)),
  'cmd-parse': () => parseCommand(),
  'cmd-mic': () => listen(),
  'cmd-cancel': () => { ui.cmd.res = null; renderAll(); },
  'cmd-run': () => act(async () => {
    const r = await WW.post('/command/run', { text: ui.cmd.text });
    ui.cmd = { text: '', res: null, busy: false, msg: r.done.length ? 'تم: ' + r.done.join('، ') : 'لم يُنفَّذ شيء.' };
  }),
  'heater-suggest': async () => {
    ui.heater.busy = true; ui.heater.msg = ''; renderAll();
    try { ui.heater.res = await WW.post('/heater/suggest', { hint: ui.heater.hint }); } catch (e) { toast(e.message); }
    ui.heater.busy = false; renderAll();
  },
  'heater-apply': () => act(async () => {
    const r = ui.heater.res;
    await WW.post('/heater/apply', { device_id: r.device_id, windows: r.items.map(i => ({ on_time: i.on_time, off_time: i.off_time })) });
    ui.heater = { hint: ui.heater.hint, res: null, busy: false,
      msg: `حُفظ جدول السخّان ✓ يستهلك ≈ ${fmt(r.total.kwh, 1)} ك.و.س يوميًا (≈ ${fmt(r.total.jod, 2)} دينار، تقديري).` };
  }),
  'heater-cancel': () => { ui.heater.res = null; renderAll(); },
  'pump-day': d => { const i = Number(d.i), a = ui.pump.days; ui.pump.days = a.includes(i) ? a.filter(x => x !== i) : [...a, i].sort(); ui.pump.res = null; renderAll(); },
  'pump-part': d => { ui.pump.part = d.k; ui.pump.res = null; renderAll(); },
  'pump-suggest': async () => {
    ui.pump.busy = true; ui.pump.msg = ''; renderAll();
    try { ui.pump.res = await WW.post('/pump/suggest', { days: ui.pump.days, part: ui.pump.part, max_min: Number(ui.pump.max) || null }); }
    catch (e) { toast(e.message); }
    ui.pump.busy = false; renderAll();
  },
  'pump-apply': () => act(async () => {
    const r = ui.pump.res;
    await WW.post('/pump/apply', { device_id: r.device_id, days: ui.pump.days, part: ui.pump.part, max_min: r.max_min });
    ui.pump.res = null;
    ui.pump.msg = `حُفظ جدول المضخة ✓ ${r.days_text} ${r.on_time}–${r.off_time}، ≈ ${fmt(r.estimate_week.jod, 2)} دينار أسبوعيًا (تقديري).`;
  }),
  'pump-cancel': () => { ui.pump.res = null; renderAll(); },
  why: async () => {
    ui.why.busy = true; renderAll();
    try { ui.why.res = await WW.api('GET', `/api/sites/${WW.site}/why`); } catch (e) { toast(e.message); }
    ui.why.busy = false; renderAll();
  },
  'bill-toggle-manual': () => { ui.bill.manual = !ui.bill.manual; renderAll(); },
  'bill-manual': () => {
    if (!(Number(ui.bill.kwh) > 0)) { ui.bill.msg = 'أدخل الاستهلاك بالكيلوواط ساعة (ك.و.س) من الفاتورة.'; renderAll(); return; }
    return billSend(WW.billManual(ui.bill));
  },
  report: async () => {
    ui.rep.busy = true; renderAll();
    try {
      const res = await fetch(`/api/sites/${WW.site}/weekly.txt`);
      ui.rep.text = await res.text();
    } catch (e) { toast(e.message); }
    ui.rep.busy = false; renderAll();
  },
  toggle: d => {
    const dev = st.devices.find(x => x.id === d.id);
    if (dev.sensitive && dev.is_on) { ui.confirmId = dev.id; renderAll(); return; }
    return act(() => WW.post(`/devices/${d.id}/toggle`, { on: !dev.is_on }));
  },
  'confirm-off': d => { ui.confirmId = null; return act(() => WW.post(`/devices/${d.id}/toggle`, { on: false, confirmed: true })); },
  'confirm-cancel': () => { ui.confirmId = null; renderAll(); },
  tariff: d => act(() => WW.post('/tariff', { type: d.type })),
  'empty-delay': d => act(() => WW.post('/empty-delay', { minutes: Number(d.min) })),
  'empty-delay-custom': () => {
    const n = Number(ui.emptyMin);
    if (ui.emptyMin === '' || !(n >= 0 && n <= 120)) { toast('اكتب مدة من 0 إلى 120 دقيقة.'); return; }
    act(async () => { await WW.post('/empty-delay', { minutes: n }); ui.emptyMin = ''; });
  },
  'alert-act': d => act(async () => { await WW.post(`/alerts/${d.id}/act`); toast('أُرسل طلب الموافقة.'); }),
  'alert-dismiss': d => act(() => WW.post(`/alerts/${d.id}/dismiss`)),
  'alert-perm': () => Notification.requestPermission().then(renderAll),
  // The "add device" and "add smart plug" wizards live in the phone app (js/app.js, js/plugs.js).
  'open-wiz': () => {
    const f = openPhone();
    const send = () => f.contentWindow && f.contentWindow.postMessage({ type: 'open-wizard' }, location.origin);
    if (f.dataset.loaded) send(); else f.addEventListener('load', send, { once: true });
  },
  'open-plug': () => {
    const f = openPhone();
    const send = () => f.contentWindow && f.contentWindow.postMessage({ type: 'open-plug' }, location.origin);
    if (f.dataset.loaded) send(); else f.addEventListener('load', send, { once: true });
  },
});

document.addEventListener('change', ev => {
  if (ev.target.id === 'bill-file' && ev.target.files[0]) {
    const file = ev.target.files[0];
    ev.target.value = '';
    billSend(WW.billPhoto(file));
  }
  if (ev.target.id === 'scenario-pick' && ev.target.value) {
    const name = ev.target.value;
    ev.target.value = '';
    ev.target.blur();
    act(() => WW.post('/scenario', { name }));
  }
});
document.addEventListener('input', ev => {
  const id = ev.target.id, v = ev.target.value;
  if (id === 'goal-text') ui.goalText = v;
  if (id === 'empty-min') ui.emptyMin = v;
  if (id === 'cmd-text') ui.cmd.text = v;
  if (id === 'teach-text') ui.teach.text = v;
  if (id === 'heater-hint') ui.heater.hint = v;
  if (id === 'pump-max') { ui.pump.max = v; ui.pump.res = null; }
  if (id === 'bill-kwh') ui.bill.kwh = v;
  if (id === 'bill-days') ui.bill.days = v;
  if (id === 'bill-amount') ui.bill.amount = v;
});
document.addEventListener('keydown', ev => {
  if (ev.key === 'Enter' && ev.target.id === 'cmd-text') parseCommand();
  if (ev.key === 'Enter' && ev.target.id === 'teach-text') teachSay(ui.teach.text);
  if (ev.key === 'Enter' && !ev.shiftKey && ev.target.id === 'goal-text') { ev.preventDefault(); document.querySelector('[data-act="set-goal"]').click(); }
});
// Opening a collapsed tool renders it at once (not on the next second).
for (const id of ['more-teach', 'more-sched', 'more-analyst']) $(id).addEventListener('toggle', () => st && renderAll());
// Remember whether the agent's plan is open (the page re-renders every second).
document.addEventListener('toggle', ev => { if (ev.target.id === 'plan-details') ui.planOpen = ev.target.open; }, true);
// Side menu: links to the closed tools open them; the link of the section in view is highlighted.
document.querySelectorAll('.nav a').forEach(a => a.addEventListener('click', () => document.querySelector('.side').classList.remove('open')));
document.querySelectorAll('.nav [data-open]').forEach(a => a.addEventListener('click', () => {
  const d = $(a.dataset.open); if (d && !d.open) d.open = true;
}));
$('nav-house').href = 'house.html?site=' + WW.site;
$('nav-stage').href = 'stage.html?site=' + WW.site;
$('nav-report').href = '/api/sites/' + WW.site + '/report';
// The assistant chat page opens on the same site.
document.querySelectorAll('a[href="assistant.html"]').forEach(a => { a.href = 'assistant.html?site=' + WW.site; });
if ('IntersectionObserver' in window) {
  // Highlight the menu link of the section in the middle of the screen ("الرئيسية" at the top).
  const links = [...document.querySelectorAll('.nav a[href^="#"]')].filter(l => l.getAttribute('href') !== '#top');
  const seen = new Set();
  const mark = () => {
    const hit = links.find(l => seen.has(l.getAttribute('href').slice(1)));
    document.querySelectorAll('.nav a[href^="#"]').forEach(l =>
      l.classList.toggle('sel', hit ? l === hit : l.getAttribute('href') === '#top'));
  };
  const io = new IntersectionObserver(es => {
    for (const e of es) e.isIntersecting ? seen.add(e.target.id) : seen.delete(e.target.id);
    mark();
  }, { rootMargin: '-40% 0px -55% 0px' });
  for (const l of links) { const t = $(l.getAttribute('href').slice(1)); if (t) io.observe(t); }
}

// Phone preview lives in a drawer and loads only when opened (saves polling when unused).
function openPhone() {
  const f = $('phone-frame');
  if (!f.src) {
    f.addEventListener('load', () => { f.dataset.loaded = '1'; }, { once: true });
    f.src = 'app.html?site=' + encodeURIComponent(WW.site) + '&embed=1';
  }
  $('phone-drawer').hidden = false;
  return f;
}
$('phone-drawer').addEventListener('click', ev => { if (ev.target.closest('[data-close]')) $('phone-drawer').hidden = true; });
document.addEventListener('keydown', ev => { if (ev.key === 'Escape') $('phone-drawer').hidden = true; });
// Show the address that is inside the QR code (for typing it by hand if needed).
fetch('/api/connect').then(r => r.json()).then(d => { $('connect-url').textContent = d.url; }).catch(() => {});
WW.billStatus().then(x => { ui.bill.status = x; }).catch(() => {});
WWSched.init({ rerender: () => st && renderAll(), refresh, toast });
WW.onAction(WW.swapActions(async msg => { await refresh(); toast(msg); }));
refresh();
setInterval(refresh, 1000);
