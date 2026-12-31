/* WattWise phone page: owner's view. Simple words, dinars instead of watts, one decision per tap.
   This is the web backup of the Flutter app; both call the same backend API. */

const { esc, fmt } = WW;
const $ = id => document.getElementById(id);

const OWNER = 'أهلًا';   // generic greeting: no personal data
const MAX_W = { lab: 200, building: 12000 }[WW.site] || 4000;
const TYPES = [
  { k: 'ac', label: 'مكيّف' }, { k: 'light', label: 'إنارة' }, { k: 'heater', label: 'مدفأة / سخّان' },
  { k: 'tv', label: 'تلفزيون / شاشة' }, { k: 'washer', label: 'غسالة ملابس / صحون' }, { k: 'pc', label: 'كمبيوتر' },
  { k: 'router', label: 'راوتر / إنترنت' }, { k: 'fridge', label: 'ثلاجة / فريزر', locked: true },
  { k: 'medical', label: 'جهاز طبي', locked: true }, { k: 'other', label: 'جهاز آخر' },
];

const ui = {
  tab: 'home', wiz: null, confirmId: null, emptyMin: '',
  goalText: 'أبقِ فاتورة هذا الشهر تحت 30 دينارًا دون إزعاج أحد في البيت',
  cmd: { text: '', res: null, busy: false, msg: '' }, listening: false,
  heater: { hint: '', res: null, busy: false, msg: '' },
  why: { res: null, busy: false }, rep: { text: '', busy: false },
  bill: { status: null, busy: false, res: null, msg: '', manual: false, kwh: '', days: '', amount: '' },
};
let st = null;

function showError(msg) {
  let el = document.querySelector('.err');
  if (!el) { el = document.createElement('div'); el.className = 'err'; document.body.appendChild(el); }
  el.textContent = msg;
  clearTimeout(showError.h);
  showError.h = setTimeout(() => el.remove(), 3500);
}

// ---------------- home tab ----------------

function statusCard() {
  const a = st.agent, last = st.last_approval;
  const dev = last && last.device_name ? last.device_name : 'الجهاز';
  let m;
  if (!st.online && st.sensors_online) m = ['#7A4A00', '#E8B65C', 'الحساسات متصلة · بلا عدّاد', 'لا يوجد عدّاد كهرباء الآن، فلا إجراءات تلقائية.'];
  else if (!st.online) m = ['#B42318', '#F3C3BD', 'لا توجد قراءات', 'عادت الأجهزة إلى وضعها الطبيعي.'];
  else if (a.estop) m = ['#B42318', '#F3C3BD', 'WattWise متوقف', 'عادت الأجهزة إلى وضعها الطبيعي.'];
  else if (a.safe_mode) m = ['#B42318', '#F3C3BD', 'لا يوجد اتصال', 'لن ننفّذ شيئًا حتى يعود الاتصال.'];
  else if (!st.goal) m = ['#7A4A00', '#E8B65C', 'بانتظار هدف', 'أعطِ الوكيل هدفًا من لوحة التحكم ليبدأ.'];
  else m = {
    analyzing: ['#7A4A00', '#E8B65C', 'جارٍ التحليل', 'جهاز يعمل في غرفة فارغة.'],
    executing: ['#15803D', '#BFE9CF', 'جارٍ الإطفاء', 'وصلت موافقتك.'],
    verified: ['#15803D', '#4ADE80', 'تم ✓', `أطفأنا ${dev} وأكّد العدّاد ذلك.`],
    rejected: ['#43434B', '#D4D4DC', 'رفضتَ، فلم نغيّر شيئًا', `بقي ${dev} كما هو.`],
    expired: ['#43434B', '#D4D4DC', 'لم يصل ردّ، فلم نفعل شيئًا', 'الصمت ليس موافقة.'],
  }[a.phase] || ['#15803D', '#BFE9CF', 'كل شيء على ما يرام', 'لا يوجد هدر الآن.'];
  return `
    <div style="border-radius:20px;background:#FFFFFF;border:1.5px solid ${m[1]};padding:14px 16px;display:flex;flex-direction:column;gap:4px">
      <span style="font-size:14px;font-weight:700;color:${m[0]}">${m[2]}</span>
      <span style="font-size:14px;line-height:1.7;color:#43434B">${m[3]}</span>
    </div>`;
}

function anomalyCard() {
  const a = st.anomaly;
  if (!a || !a.open) return '';
  // Already shown as a warning card (alertCards) unless the human dismissed it.
  if (((st.alerts || {}).items || []).some(x => x.active && ['unknown_device', 'anomaly'].includes(x.kind))) return '';
  const msg = a.kind === 'extra'
    ? `جهاز غير معروف يستهلك ≈ ${a.residual_w} واط. تحقّق إن كان هناك جهاز يعمل دون حاجة.`
    : `الاستهلاك أقل من المتوقع بنحو ${-a.residual_w} واط. ربما يوجد جهاز مفصول أو معطّل.`;
  return `
    <div style="border-radius:20px;background:#FFF3DB;border:1.5px solid #E8B65C;padding:14px 16px;display:flex;flex-direction:column;gap:4px">
      <span style="font-size:14px;font-weight:700;color:#7A4A00">استهلاك غير معتاد</span>
      <span style="font-size:14px;line-height:1.7;color:#43434B">${msg}</span>
    </div>`;
}

// Agent warnings that are still true (high use, near the next tier, danger...).
// "Forgot the pump?": its own dark card with a live timer, so it is not lost among other warnings.
function pumpAlertCard() {
  const a = ((st.alerts || {}).items || []).find(x => x.kind === 'pump_long' && x.active && !x.user_state);
  const p = a && (st.pumps || []).find(x => x.id === a.device_id);
  if (!p || p.running_min == null) return '';
  const m = p.running_min, t = `${Math.floor(m)}:${String(Math.floor((m % 1) * 60)).padStart(2, '0')}`;
  const pct = Math.min(100, p.usual_min / Math.max(m, 1) * 100).toFixed(0);
  return `
    <div role="alert" style="border-radius:24px;background:#111116;border:2px solid #FFB35C;padding:16px;display:flex;flex-direction:column;gap:10px;color:#C8C8D2">
      <div style="display:flex;align-items:center;gap:12px">
        <b class="mono" dir="ltr" style="font-size:30px;color:#FFB35C;animation:ww-pulse 1.4s infinite">${t}</b>
        <div style="flex:1"><b style="color:#fff;font-size:17px">${esc(a.title)}</b><br><span style="font-size:12.5px">عادةً ${p.usual_min} دقيقة</span></div>
      </div>
      <div style="height:6px;border-radius:3px;background:#FF9C8A;overflow:hidden"><div style="height:100%;width:${pct}%;background:#7CC4FF;margin-inline-start:auto"></div></div>
      <span style="font-size:14px;line-height:1.7">${esc(p.name)} تعمل منذ ${Math.floor(m)} دقيقة. قد يكون الخزان ممتلئًا.</span>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
        ${a.can_act ? `<button data-act="alert-act" data-id="${a.id}" style="height:52px;border-radius:16px;border:0;background:#FFB35C;color:#0B0B0F;font-size:16px;font-weight:700;cursor:pointer">أطفئها؟</button>` : ''}
        <button data-act="alert-dismiss" data-id="${a.id}" style="height:52px;border-radius:16px;border:1px solid #4A4A55;background:transparent;color:#fff;font-size:16px;font-weight:600;cursor:pointer">اتركها</button>
      </div>
      <span style="font-size:11.5px;color:#B4B4BE;text-align:center">«أطفئها؟» يرسل طلب موافقة فقط.</span>
    </div>`;
}

function alertCards() {
  const items = ((st.alerts || {}).items || []).filter(a => a.active && !a.user_state && a.kind !== 'pump_long');
  return items.map(a => {
    const c = a.level === 'danger' ? ['#FDECEA', '#B42318', '#B42318'] : ['#FFF3DB', '#E8B65C', '#7A4A00'];
    return `
    <div style="border-radius:20px;background:${c[0]};border:1.5px solid ${c[1]};padding:14px 16px;display:flex;flex-direction:column;gap:6px">
      <span style="font-size:14px;font-weight:700;color:${c[2]}">${esc(a.title)}</span>
      <span style="font-size:14px;line-height:1.7;color:#43434B">${esc(a.body)}</span>
      <div style="display:flex;gap:8px">
        ${a.can_act ? `<button data-act="alert-act" data-id="${a.id}" class="btn-dark" style="height:42px;flex:1.4;font-size:15px">أطفئه؟</button>` : ''}
        <button data-act="alert-dismiss" data-id="${a.id}" style="height:42px;flex:1;border-radius:14px;border:1.5px solid ${c[1]};background:transparent;font-size:14px;cursor:pointer">تجاهل</button>
      </div>
    </div>`;
  }).join('');
}

// The approval card: the same story as the website (countdown, title, reason, two equal buttons,
// "no reply = no action"). This is the card the judge answers on his own phone.
function approvalCard() {
  const p = st.pending;
  const left = Math.max(0, p.expires_in_s);
  const pct = p.timeout_s ? (left / p.timeout_s * 100).toFixed(1) : 0;
  const mm = Math.floor(left / 60), ss = String(left % 60).padStart(2, '0');
  const dev = p.device_id && st.devices.find(d => d.id === p.device_id);
  return `
    <div role="region" aria-label="طلب موافقة" style="border-radius:24px;background:#FFF3DB;border:2px solid #E8B65C;padding:18px;display:flex;flex-direction:column;gap:12px;box-shadow:0 12px 32px -18px rgba(122,74,0,.5)">
      <div style="display:flex;align-items:center;gap:8px">
        <span style="display:inline-flex;align-items:center;gap:8px;height:28px;padding:0 12px;border-radius:999px;background:#7A4A00;color:#FFF3DB;font-size:13px;font-weight:600"><span style="width:7px;height:7px;border-radius:50%;background:#FFF3DB;animation:ww-pulse 1.2s infinite"></span>بانتظار موافقتك</span>
        <span style="flex:1"></span>
        <b class="mono" style="font-size:28px;color:#5E3A00" dir="ltr">${mm}:${ss}</b>
      </div>
      <div style="height:6px;border-radius:3px;background:#F1D9A6;overflow:hidden"><div style="height:100%;width:${pct}%;background:#7A4A00;border-radius:3px;margin-inline-start:auto;transition:width 1s linear"></div></div>
      <div style="font-size:24px;font-weight:700;line-height:1.35;color:#0B0B0F">${esc(p.title)}</div>
      <div style="font-size:15px;line-height:1.7;color:#5E3A00">${esc(p.reason)}</div>
      ${p.details.alternative ? `<div style="font-size:13px;line-height:1.6;color:#5E3A00">البديل: ${esc(p.details.alternative)}</div>` : ''}
      <div style="display:grid;grid-template-columns:${dev && dev.is_on ? '1fr 1fr' : '1fr'};gap:8px">
        ${dev && dev.is_on ? `<div style="background:#fff;border-radius:12px;padding:8px 12px"><span style="font-size:11.5px;color:#64646E">يسحب الآن</span><br><b class="mono" dir="ltr" style="color:#0B0B0F">${dev.est_w} W</b></div>` : ''}
        <div style="background:#fff;border-radius:12px;padding:8px 12px"><span style="font-size:11.5px;color:#64646E">توفير · تقديري</span><br><b class="mono" dir="ltr" style="color:#0B0B0F">${fmt(p.details.saving_jod_per_hour, 3)} JD/h</b></div>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
        <button data-act="approve" data-id="${p.id}" class="btn-dark" style="height:58px;border-radius:16px;font-size:17px">موافقة</button>
        <button data-act="reject" data-id="${p.id}" style="height:58px;border-radius:16px;border:2px solid #0B0B0F;background:#fff;color:#0B0B0F;font-size:17px;font-weight:700;cursor:pointer">رفض</button>
      </div>
      <span style="font-size:12.5px;color:#5E3A00;text-align:center">إن لم تردّ خلال الوقت، لن يُنفَّذ شيء. الصمت ليس موافقة.</span>
    </div>`;
}

function homeTab() {
  const w = st.meter.power_w || 0;
  const g = WW.gauge(w, MAX_W);
  const b = st.bill;
  const goalJd = st.goal && st.goal.bill_target_jd;
  const projColor = goalJd && b.bill_projected > goalJd ? '#FFB35C' : '#A9A4F7';
  const ticks = Array.from({ length: 21 }, (_, i) => {
    const major = i % 5 === 0, lit = i / 20 <= g.frac;
    return `<div style="position:absolute;left:75px;top:80px;width:${major ? 2 : 1}px;height:${major ? 7 : 4}px;background:${lit ? (major ? '#F5F5F7' : '#B4B4BE') : (major ? '#4A4A55' : '#2A2A33')};transform-origin:0 0;transform:rotate(${-90 + i * 9}deg) translate(-50%,-54px)"></div>`;
  }).join('');
  const odo = WW.odometer(b.kwh_now).map((d, i) => `
    <div style="width:15px;height:22px;overflow:hidden;border-radius:3px;background:${i === 5 ? '#3A1512' : '#1B1B22'};box-shadow:inset 0 5px 5px -4px rgba(0,0,0,.8), inset 0 -5px 5px -4px rgba(0,0,0,.8)">
      <div style="display:flex;flex-direction:column;transform:translateY(${-d * 22}px);transition:transform .9s cubic-bezier(.45,.05,.2,1)">
        ${[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => `<span class="mono" style="height:22px;display:grid;place-items:center;font-size:13px;font-weight:600;color:${i === 5 ? '#FF9C8A' : '#FFFFFF'}">${n}</span>`).join('')}
      </div>
    </div>`).join('');
  const roomMax = MAX_W * 0.6;
  const bars = st.rooms.map(r => {
    const color = r.waste ? '#FFB35C' : r.power_w > 0 ? '#A9A4F7' : '#4A4A55';
    const base = r.waste ? '#7A4A00' : r.power_w > 0 ? '#26223F' : '#1E1E26';
    return `<div style="flex:1;min-width:0;height:100%;display:flex;align-items:flex-end;justify-content:center"><div style="width:100%;max-width:26px;height:${Math.max(1.5, Math.min(100, r.power_w / roomMax * 100)).toFixed(1)}%;min-height:2px;border-radius:4px 4px 1px 1px;background:linear-gradient(to top,${base},${color});transition:height 1.1s cubic-bezier(.34,1.35,.64,1), background .5s"></div></div>`;
  }).join('');
  const names = st.rooms.map(r => `<span style="flex:1;min-width:0;text-align:center;font-size:9px;color:#B4B4BE;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(r.name)}</span>`).join('');
  const projPct = goalJd ? Math.min(100, b.bill_projected / goalJd * 100) : 0;
  const kw = MAX_W > 1000 ? fmt(w / 1000, 2) : fmt(w, 0);
  return `
    <div style="display:flex;flex-direction:column;gap:12px">
      ${st.pending ? approvalCard() : ''}
      ${pumpAlertCard()}
      ${commandCard()}
      <div style="border-radius:24px;background:radial-gradient(120% 90% at 50% 0%,#1E1E26,#111116);color:#F5F5F7;padding:14px;display:flex;flex-direction:column;gap:10px;box-shadow:0 14px 26px -18px rgba(20,20,10,0.6);animation:ww-rise .6s both">
        <div style="display:flex;align-items:center;gap:10px" dir="ltr">
          <div style="position:relative;width:150px;height:96px;flex:none">
            <div style="position:absolute;left:35px;top:30px;width:80px;height:80px;border-radius:50%;background:${g.color};filter:blur(34px);opacity:.28;transition:background .8s"></div>
            <svg width="150" height="86" viewBox="0 0 150 86" style="position:absolute;inset:0;overflow:visible">
              <path d="M 13 80 A 62 62 0 0 1 137 80" fill="none" stroke="#2A2A33" stroke-width="9" stroke-linecap="round"></path>
              <path d="M 13 80 A 62 62 0 0 1 137 80" fill="none" stroke="${g.color}" stroke-width="9" stroke-linecap="round" stroke-dasharray="194.8" stroke-dashoffset="${(194.8 * (1 - g.frac)).toFixed(1)}" style="transition:stroke-dashoffset 1.1s cubic-bezier(.34,1.25,.64,1), stroke .8s"></path>
            </svg>
            ${ticks}
            <div style="position:absolute;left:73.5px;top:30px;width:3px;height:50px;border-radius:2px;background:linear-gradient(to top,#F5F5F7,${g.color});transform-origin:50% 100%;transform:rotate(${g.needleDeg}deg);transition:transform 1.1s cubic-bezier(.34,1.45,.64,1)"></div>
            <div style="position:absolute;left:68px;top:73px;width:14px;height:14px;border-radius:50%;background:#111116;border:2.5px solid #F5F5F7"></div>
            <span class="mono" style="position:absolute;left:6px;top:86px;font-size:9px;color:#B4B4BE">0</span>
            <span class="mono" style="position:absolute;right:2px;top:86px;font-size:9px;color:#B4B4BE">${MAX_W > 1000 ? MAX_W / 1000 + 'kW' : MAX_W + 'W'}</span>
          </div>
          <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:6px;align-items:flex-end" dir="rtl">
            <span style="font-size:11px;color:#B4B4BE">الحمل الآن</span>
            <div style="display:flex;align-items:baseline;gap:4px" dir="ltr"><span class="mono" style="font-size:28px;font-weight:600;line-height:1">${kw}</span><span class="mono" style="font-size:11px;color:#B4B4BE">${MAX_W > 1000 ? 'kW' : 'W'}</span></div>
            <div style="display:flex;gap:2px;padding:4px;border-radius:7px;background:#0B0B0F;border:1px solid #2A2A33" dir="ltr">${odo}</div>
            <span style="font-size:10px;color:#B4B4BE">ك.و.س هذا الشهر</span>
          </div>
        </div>
        <div style="display:flex;flex-direction:column;gap:3px">
          <div style="height:40px;display:flex;align-items:flex-end;gap:6px;border-bottom:1px solid #2A2A33">${bars}</div>
          <div style="display:flex;gap:6px">${names}</div>
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;padding-top:8px;border-top:1px solid #2A2A33">
          <div style="display:flex;justify-content:space-between;align-items:baseline">
            <span style="font-size:12px;color:#B4B4BE">الفاتورة حتى الآن</span>
            <span class="mono" style="font-size:12px;white-space:nowrap" dir="ltr"><span style="font-size:18px;font-weight:600">${fmt(b.bill_now, 2)}</span> JD</span>
          </div>
          ${goalJd ? `
          <div style="height:4px;border-radius:2px;background:#2A2A33;overflow:hidden;display:flex"><div style="width:${projPct.toFixed(1)}%;background:${projColor};transition:width 1s"></div></div>
          <div style="display:flex;justify-content:space-between;font-size:11px;color:#B4B4BE"><span>متوقّع آخر الشهر</span><span class="mono" style="white-space:nowrap" dir="ltr"><span style="color:${projColor}">${fmt(b.bill_projected, 1)}</span> / ${fmt(goalJd)} JD</span></div>` : ''}
          <span style="font-size:12px;line-height:1.55;color:#C9C5FF">${esc(b.message)}</span>
        </div>
      </div>
      ${st.pending ? '' : statusCard()}
      ${WW.swapCard(st)}
      ${WW.identify(st)}
      ${alertCards()}
      ${anomalyCard()}
    </div>`;
}

// ---------------- devices tab (with add-device wizard) ----------------

// A phone charger (before "جهاز آخر"): the judges' favourite "add this live" device. w = its usual label watts.
TYPES.splice(TYPES.length - 1, 0, { k: 'charger', label: 'شاحن موبايل', w: 10 });

function wizard() {
  const z = ui.wiz;
  const learn = st.learn;
  const learnedW = learn && learn.status === 'done' ? learn.learned_w : 0;
  const measuring = learn && learn.status === 'measuring';
  const t = TYPES.find(x => x.k === z.type);
  const chip = sel => `border:1.5px solid ${sel ? '#0B0B0F' : '#E6E6EC'};background:${sel ? '#0B0B0F' : '#FFFFFF'};color:${sel ? '#F5F5F7' : '#0B0B0F'}`;
  // The real lab before its PZEM reads: no step to measure, so the watts come from the device's label.
  const byLabel = st.source === 'device' && !st.online;
  const canNext = [!!z.type, !!z.room, byLabel ? Number(z.labelW) >= 1 : learnedW > 0, true][z.step];
  const titles = ['ما نوع الجهاز؟', 'أين يوجد؟', 'لنتعرّف عليه', 'ما المسموح لـWattWise؟'];
  let body = '';
  if (z.step === 0) {
    body = `<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${TYPES.map(x =>
      `<button data-act="wiz-type" data-k="${x.k}" style="min-height:52px;border-radius:16px;${chip(z.type === x.k)};font-size:14px;font-weight:600;cursor:pointer;padding:8px">${x.label}</button>`).join('')}</div>`;
  } else if (z.step === 1) {
    const ph = t && z.room ? t.label.split(' / ')[0] + ' ' + (st.rooms.find(r => r.id === z.room) || {}).name : 'اسم الجهاز';
    body = `<div style="display:flex;flex-direction:column;gap:12px">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${st.rooms.map(r =>
        `<button data-act="wiz-room" data-id="${esc(r.id)}" style="min-height:48px;border-radius:16px;${chip(z.room === r.id)};font-size:14px;font-weight:600;cursor:pointer">${esc(r.name)}</button>`).join('')}</div>
      <label style="display:flex;flex-direction:column;gap:6px;font-size:13px;color:#64646E">الاسم (اختياري)
        <input id="wiz-name" value="${esc(z.name)}" placeholder="${esc(ph)}" style="height:50px;border-radius:16px;border:1.5px solid #E6E6EC;background:#FFFFFF;padding:0 14px;font-size:15px;color:#0B0B0F;outline:none">
      </label></div>`;
  } else if (z.step === 2 && byLabel) {
    if (z.labelW == null) z.labelW = String((t && t.w) || 50);
    body = `<div style="display:flex;flex-direction:column;gap:12px">
      <div style="border-radius:20px;background:#FFFFFF;padding:16px;display:flex;flex-direction:column;gap:10px;font-size:14px;line-height:1.7">
        <span>عدّاد المختبر (PZEM) لا يرسل قراءات الآن، فلا أستطيع قياس بصمته.</span>
        <label style="display:flex;align-items:center;gap:10px">كم واط مكتوب على ملصق الجهاز؟
          <input id="wiz-w" type="number" min="1" max="3500" inputmode="numeric" dir="ltr" value="${esc(z.labelW)}" style="width:96px;height:46px;border-radius:14px;border:1.5px solid #E6E6EC;text-align:center;font-size:16px"> W</label>
        <span style="color:#64646E;font-size:13px">رقم تقديري، مش قياس. يظهر الجهاز في المختبر بخط من العدّاد، وبدون ريلاي: الوكيل يراقبه وينبّه فقط.</span>
      </div></div>`;
  } else if (z.step === 2) {
    body = `<div style="display:flex;flex-direction:column;gap:12px">
      <div style="border-radius:20px;background:#FFFFFF;padding:16px;display:flex;flex-direction:column;gap:10px;font-size:14px;line-height:1.7">
        <span>١. تأكّد أن الجهاز موصول بمقبس ذكي (يركّبه كهربائي).</span>
        <span>٢. عندما تكون جاهزًا، شغّل الجهاز من زرّه ثم اضغط «شغّلته».</span>
        <span style="color:#64646E;font-size:13px">يقيس WattWise قفزة الواط على العدّاد الرئيسي، وهذه هي بصمة الجهاز.</span>
      </div>
      ${!measuring && !learnedW ? `<button data-act="wiz-learn" class="btn-dark" style="height:56px;font-size:16px">شغّلته</button>` : ''}
      ${measuring ? `<div style="height:56px;border-radius:18px;background:#E7F8EE;display:flex;align-items:center;justify-content:center;gap:10px;font-size:15px;color:#15803D;font-weight:600"><span style="width:10px;height:10px;border-radius:50%;background:#15803D;animation:ww-pulse 0.8s infinite"></span>جاري التعرّف على البصمة…</div>` : ''}
      ${learnedW ? `<div style="border-radius:20px;background:#E7F8EE;padding:16px;display:flex;justify-content:space-between;align-items:center">
          <div style="display:flex;flex-direction:column;gap:2px">
            <span style="font-size:13px;color:#15803D">تعرّفنا عليه ✓</span>
            <span class="mono" style="font-size:26px;font-weight:500" dir="ltr">+${learnedW} W</span>
            <span style="font-size:12px;color:#15803D">≈ ${fmt(learnedW / 1000 * st.bill.price_jod_per_kwh, 3)} دينار في الساعة</span>
          </div>
          <button data-act="wiz-learn" style="height:44px;padding:0 14px;border-radius:14px;border:1.5px solid #4ADE80;background:transparent;font-size:13px;font-weight:600;cursor:pointer">أعد القياس</button>
        </div>` : ''}
      </div>`;
  } else {
    body = st.source === 'device' && !(t && t.locked)
      ? `<div style="border-radius:20px;background:#FFFFFF;padding:16px;font-size:14px;line-height:1.7">ريليه المختبر للّمبة والمروحة فقط، فهذا الجهاز بدون ريلاي: الوكيل يراقبه وينبّهك، وأنت تشغّله وتطفيه بإيدك.</div>`
      : t && t.locked
      ? `<div style="border-radius:20px;background:#FDECEA;padding:16px;font-size:14px;line-height:1.7;color:#B42318">هذا جهاز حرج (T2). سنراقب استهلاكه فقط، ولا يمكن لأحد (لا الوكيل ولا التطبيق) إطفاؤه. محمي برمجيًا.</div>`
      : `<div style="border-radius:20px;background:#FFFFFF;padding:16px;display:flex;align-items:center;gap:12px">
          <div style="flex:1;display:flex;flex-direction:column;gap:4px">
            <span style="font-size:15px;font-weight:600">يقترح الوكيل إطفاءه عند وجود هدر</span>
            <span style="font-size:12.5px;line-height:1.6;color:#64646E">يسألك دائمًا قبل أي إجراء. إن عطّلت هذا الخيار، يبقى التحكم يدويًا فقط.</span>
          </div>
          <button data-act="wiz-allow" style="width:52px;height:32px;border-radius:16px;border:none;background:${z.allow ? '#0B0B0F' : '#D4D4DC'};position:relative;cursor:pointer;flex:none;padding:0">
            <span style="position:absolute;top:4px;${z.allow ? 'left' : 'right'}:4px;width:24px;height:24px;border-radius:50%;background:${z.allow ? '#A9A4F7' : '#FFFFFF'};box-shadow:0 1px 3px rgba(0,0,0,0.2)"></span>
          </button>
        </div>`;
  }
  return `
    <div style="display:flex;flex-direction:column;gap:14px">
      <div style="display:flex;flex-direction:column;gap:8px">
        <div style="display:flex;justify-content:space-between;font-size:12px;color:#64646E"><span>جهاز جديد</span><span class="mono" dir="ltr">${z.step + 1} / 4</span></div>
        <div style="height:4px;border-radius:2px;background:#E6E6EC;overflow:hidden;display:flex"><div style="width:${(z.step + 1) * 25}%;background:#0B0B0F"></div></div>
      </div>
      <span style="font-size:22px;font-weight:700">${titles[z.step]}</span>
      ${body}
      <div style="display:grid;grid-template-columns:1fr 1.5fr;gap:8px;padding-top:4px">
        <button data-act="wiz-back" class="btn-line" style="height:52px;font-size:15px">${z.step === 0 ? 'إلغاء' : 'رجوع'}</button>
        <button data-act="wiz-next" style="height:52px;border-radius:18px;border:none;background:${canNext ? '#0B0B0F' : '#D4D4DC'};color:${canNext ? '#F5F5F7' : '#B4B4BE'};font-size:15px;font-weight:700;cursor:pointer">${z.step === 3 ? 'إضافة الجهاز' : 'التالي'}</button>
      </div>
    </div>`;
}

function devicesTab() {
  if (ui.plugWiz) return plugWizard();   // js/plugs.js
  if (ui.wiz) return wizard();
  const onCount = st.devices.filter(d => d.is_on).length;
  const confirmDev = st.devices.find(d => d.id === ui.confirmId);
  const items = st.devices.map(d => {
    const on = d.is_on, locked = d.tier === 'T2';
    return `
      <div style="border-radius:18px;background:#FFFFFF;padding:12px 14px;display:flex;flex-direction:column;gap:8px">
        <div style="display:flex;align-items:center;gap:12px">
          <div style="flex:1;display:flex;flex-direction:column;gap:2px;min-width:0">
            <span style="font-size:15px;font-weight:600">${esc(d.name)}</span>
            <span style="font-size:12px;color:#64646E">${esc(d.room_name)} · ${locked ? 'محمي · يعمل دائمًا' : on ? 'يعمل' : 'مطفأ'}</span>
          </div>
          <button data-act="toggle" data-id="${esc(d.id)}" aria-label="${esc(d.name)}" style="width:52px;height:32px;border-radius:16px;border:none;background:${locked ? '#F3C3BD' : on ? '#0B0B0F' : '#D4D4DC'};position:relative;cursor:pointer;flex:none;padding:0">
            <span style="position:absolute;top:4px;${on ? 'left' : 'right'}:4px;width:24px;height:24px;border-radius:50%;background:${locked ? '#B42318' : on ? '#A9A4F7' : '#FFFFFF'};box-shadow:0 1px 3px rgba(0,0,0,0.2)"></span>
          </button>
        </div>
        ${plugLine(d)}
      </div>`;
  }).join('');
  return `
    <div style="display:flex;flex-direction:column;gap:8px">
      <button data-act="open-plug" style="height:52px;border-radius:18px;border:none;background:#0B0B0F;color:#F5F5F7;font-size:15px;font-weight:700;cursor:pointer">🔌 + إضافة مقبس ذكي (Wi-Fi)</button>
      <button data-act="open-wiz" style="height:52px;border-radius:18px;border:1.5px dashed #A3A3AD;background:transparent;color:#0B0B0F;font-size:15px;font-weight:600;cursor:pointer">+ إضافة جهاز عبر العدّاد الرئيسي</button>
      ${st.agent.safe_mode ? `<div style="border-radius:18px;background:#FFF3DB;border:1.5px solid #E8B65C;padding:14px 16px;font-size:13.5px;line-height:1.6;color:#5E3A00">الراوتر مطفأ. WattWise في الوضع الآمن ولن ينفّذ شيئًا.</div>` : ''}
      ${confirmDev ? `
      <div style="border-radius:20px;background:#FFF3DB;border:1.5px solid #E8B65C;padding:16px;display:flex;flex-direction:column;gap:10px">
        <span style="font-size:15px;font-weight:700">إطفاء ${esc(confirmDev.name)}؟</span>
        <span style="font-size:13.5px;line-height:1.6;color:#5E3A00">سينقطع التطبيق ولن تصلك طلبات موافقة حتى تعيد تشغيله من الجهاز نفسه.</span>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
          <button data-act="confirm-cancel" style="height:48px;border-radius:16px;border:1.5px solid #E8B65C;background:transparent;font-size:15px;font-weight:600;cursor:pointer">لا</button>
          <button data-act="confirm-off" data-id="${esc(confirmDev.id)}" class="btn-dark" style="height:48px;font-size:15px">نعم، أطفئه</button>
        </div>
      </div>` : ''}
      <span class="sub">يعمل ${onCount} من ${st.devices.length}</span>
      ${items}
    </div>`;
}

// ---------------- bill tab ----------------

function billTab() {
  const b = st.bill, s = st.savings;
  const opts = b.types.map(o => `<button data-act="tariff" data-type="${o.key}" style="height:44px;border-radius:12px;border:none;background:${b.type === o.key ? '#FFFFFF' : 'transparent'};color:${b.type === o.key ? '#0B0B0F' : '#64646E'};font-size:14.5px;font-weight:700;cursor:pointer;box-shadow:${b.type === o.key ? '0 1px 4px rgba(0,0,0,0.12)' : 'none'}">${esc(o.label)}</button>`).join('');
  const tiers = b.segments.map(t => {
    const range = t.to_kwh === null ? `أكثر من ${t.from_kwh} ك.و.س` : `${t.from_kwh + 1}–${t.to_kwh} ك.و.س`;
    return `<div style="display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:12px;background:${t.active ? '#0B0B0F' : '#F5F5F7'}">
      <span style="font-size:13px;flex:1;color:${t.active ? '#F5F5F7' : '#0B0B0F'}">${range}</span>
      <span class="mono" style="font-size:13px;font-weight:600;color:${t.active ? '#F5F5F7' : '#0B0B0F'}">${t.fils} فلس</span></div>`;
  }).join('');
  const breakdown = st.breakdown.map(x => `
    <div style="display:flex;flex-direction:column;gap:6px">
      <div style="display:flex;justify-content:space-between;font-size:14px"><span>${esc(x.name)}</span><span class="mono" dir="ltr">${fmt(x.jod, 2)} JD</span></div>
      <div style="height:6px;border-radius:3px;background:#EFEFF3;overflow:hidden;display:flex"><div style="width:${x.pct}%;background:#0B0B0F"></div></div>
    </div>`).join('') || '<span class="sub">لا توجد بيانات كافية بعد.</span>';
  return `
    <div style="display:flex;flex-direction:column;gap:12px">
      ${billExtras()}
      <div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:12px">
        <span class="sub">نوع اشتراكك (مذكور في فاتورتك)</span>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:4px;border-radius:16px;background:#F5F5F7">${opts}</div>
        <span style="font-size:12.5px;line-height:1.6;color:#64646E">${esc(b.who)}</span>
        <div style="display:flex;flex-direction:column;gap:6px">${tiers}</div>
        <span style="font-size:13px;line-height:1.6">${esc(b.message)}</span>
      </div>
      <div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:14px">
        <span class="sub">توزيع التكلفة (حسب بصمة كل جهاز)</span>
        ${breakdown}
      </div>
      <div style="border-radius:22px;background:#E7F8EE;padding:18px;display:flex;flex-direction:column;gap:6px">
        <span style="font-size:13px;color:#15803D">التوفير (مُقاس فعليًا)</span>
        <span class="mono" style="font-size:30px;font-weight:500" dir="ltr">${fmt(s.jod, 3)} JD</span>
        <span style="font-size:12.5px;color:#15803D">${fmt(s.kwh, 2)} ك.و.س · ${s.co2_kg === null ? '—' : fmt(s.co2_kg, 2)} كغ CO₂ أقل</span>
      </div>
      ${st.forecast ? `<div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:6px">
        <span class="sub">المتوقّع للساعات الـ${st.forecast.steps.length} القادمة</span>
        <span class="mono" style="font-size:22px;font-weight:500" dir="ltr">${fmt(st.forecast.jod, 2)} JD · ${fmt(st.forecast.kwh, 1)} kWh</span>
        <span style="font-size:12.5px;color:#64646E">${st.forecast.accuracy.hours ? `خطأ التوقّع ≈ ${fmt(st.forecast.accuracy.mean_err_pct, 0)}% (مقاس بالعدّاد)` : 'جارٍ قياس دقة التوقّع'}</span>
      </div>` : ''}
    </div>`;
}

// ---------------- new design: commands, schedules, goal, why, report ----------------

const micOk = !!(window.SpeechRecognition || window.webkitSpeechRecognition);
const field = 'height:48px;border-radius:16px;border:1.5px solid #E6E6EC;background:#FFFFFF;padding:0 14px;font-size:15px;font-family:inherit;color:#0B0B0F;outline:none;min-width:0';
const estText = e => e ? `≈ ${fmt(e.kwh, 1)} ك.و.س/يوم · ≈ ${fmt(e.jod, 2)} دينار/يوم (تقديري، غير مُقاس)` : '';

// Typed or spoken order: the server understands it, the Policy Guard checks it, you confirm.
function commandCard() {
  const c = ui.cmd, r = c.res;
  const result = !r ? '' : `<div style="display:flex;flex-direction:column;gap:8px">
      <span style="font-size:14px;line-height:1.6">${esc(r.clarify || r.reply)}</span>
      ${r.items.map(i => `<div style="display:flex;gap:10px;align-items:baseline;padding:10px 12px;border-radius:12px;background:#F5F5F7">
        <span style="font-weight:700;color:${i.ok ? '#15803D' : '#B42318'}">${i.ok ? '✓' : '✕'}</span>
        <span style="display:flex;flex-direction:column;gap:2px"><span style="font-size:14px">${esc(i.label)}</span><span style="font-size:12px;color:#64646E">${esc(i.why)}</span></span></div>`).join('')}
      <div style="display:grid;grid-template-columns:1fr 1.4fr;gap:8px">
        <button data-act="cmd-cancel" class="btn-line" style="height:48px;border-radius:16px;font-size:15px">لا</button>
        ${r.items.some(i => i.ok) ? '<button data-act="cmd-run" class="btn-dark" style="height:48px;border-radius:16px;font-size:15px">نعم، نفّذ</button>' : ''}
      </div></div>`;
  return `<div style="border-radius:22px;background:#FFFFFF;padding:14px;display:flex;flex-direction:column;gap:10px">
      <div style="display:flex;gap:8px">
        <input id="cmd-text" value="${esc(c.text)}" aria-label="تحدّث أو اكتب أمرك للوكيل" placeholder="مثلًا: أطفئ مكيّف غرفة النوم" style="flex:1;${field}">
        ${micOk ? `<button data-act="cmd-mic" aria-label="تحدّث" style="width:48px;height:48px;border-radius:16px;border:1.5px solid #0B0B0F;background:${ui.listening ? '#FF9C8A' : 'transparent'};color:${ui.listening ? '#fff' : 'inherit'};cursor:pointer;flex:none;display:grid;place-items:center"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg></button>` : ''}
        <button data-act="cmd-parse" class="btn-dark" style="height:48px;padding:0 14px;border-radius:16px;font-size:14px;flex:none">${c.busy ? 'جارٍ الفهم…' : 'نفّذ'}</button>
      </div>${result}
      ${c.msg ? `<span style="font-size:13.5px;color:#15803D;font-weight:600">${esc(c.msg)}</span>` : ''}
    </div>`;
}

function schedTab() {
  const h = ui.heater, hr = h.res;
  const hasHeater = st.devices.some(d => d.kind === 'heater' && d.tier === 'T1' && !d.sensitive);
  const heater = !hasHeater ? '' : `<div style="border-radius:22px;background:#E7F8EE;padding:18px;display:flex;flex-direction:column;gap:10px">
      <span style="font-size:17px;font-weight:700">سخّان الماء الذكي</span>
      <span style="font-size:13px;line-height:1.65;color:#15803D">يعمل قبل الاستحمام فقط، ولا يزيد عن ٣ ساعات متواصلة.</span>
      <input id="heater-hint" value="${esc(h.hint)}" aria-label="متى تستحمّون؟" placeholder="متى تستحمّون؟ مثلًا: الصباح ٦:٣٠" style="${field};border-color:#4ADE80">
      <button data-act="heater-suggest" class="btn-dark" style="height:50px;border-radius:16px;font-size:15px">${h.busy ? 'جارٍ التخطيط…' : 'اقترح جدولًا للسخّان'}</button>
      ${hr ? `<div style="display:flex;flex-direction:column;gap:8px">
        <span style="font-size:14px;line-height:1.6">${esc(hr.reply)}</span>
        ${hr.items.map(i => `<div style="padding:10px 12px;border-radius:12px;background:#FFFFFF;display:flex;flex-direction:column;gap:2px">
          <span class="mono" style="font-size:14px;font-weight:600" dir="ltr">${esc(i.on_time)} → ${esc(i.off_time)}</span>
          <span style="font-size:13px">${esc(i.why)}</span><span style="font-size:12px;color:#4A4A55">${estText(i.estimate)}</span></div>`).join('')}
        <span style="font-size:13px;color:#15803D;font-weight:600">المجموع ≈ ${fmt(hr.total.kwh, 1)} ك.و.س يوميًا ≈ ${fmt(hr.total.jod, 2)} دينار (تقديري، غير مُقاس)</span>
        <div style="display:grid;grid-template-columns:1fr 1.4fr;gap:8px">
          <button data-act="heater-cancel" class="btn-line" style="height:48px;border-radius:16px;font-size:15px;border-color:#4ADE80">لا</button>
          ${hr.items.length ? '<button data-act="heater-apply" class="btn-dark" style="height:48px;border-radius:16px;font-size:15px">نعم، اعتمده</button>' : ''}
        </div></div>` : ''}
      ${h.msg ? `<span style="font-size:13.5px;line-height:1.6;color:#15803D;font-weight:600">${esc(h.msg)}</span>` : ''}
    </div>`;
  // Home / Building / Lab, devices grouped by room, detailed schedules (js/schedule.js).
  const showHeater = WWSched.state.site === WW.site && !WWSched.state.dev;
  return `<div style="display:flex;flex-direction:column;gap:12px">
      ${WWSched.render({ theme: 'light', layout: 'drill' })}
      ${showHeater ? heater : ''}
    </div>`;
}

// Goal in plain words, "why is my bill like this?" and the weekly report (top of the bill tab).
function billExtras() {
  const p = st.plan, w = ui.why.res, rep = ui.rep;
  const plan = !(st.goal && p && p.steps.length) ? '' : `<div style="display:flex;flex-direction:column;gap:8px;padding-top:4px">
      ${p.summary ? `<span style="font-size:14px;line-height:1.65">${esc(p.summary)}</span>` : ''}
      ${p.steps.map((x, i) => {
        const t1 = (p.tags || [])[i] === 'T1';
        return `<div style="padding:10px 12px;border-radius:12px;background:#F5F5F7;display:flex;flex-direction:column;gap:2px">
          <span style="font-size:11px;color:${t1 ? '#7A4A00' : '#15803D'};font-weight:600">${t1 ? 'T1 · بموافقتك' : 'T0 · تلقائي'}</span>
          <span style="font-size:13.5px;line-height:1.55">${esc(x)}</span></div>`;
      }).join('')}</div>`;
  return `
    <div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:10px">
      <span class="sub">هدفك بكلماتك</span>
      ${st.goal ? `<span style="font-size:15px;font-weight:600;line-height:1.5">«${esc(st.goal.text)}»</span>` : ''}
      <input id="goal-text" value="${esc(ui.goalText)}" aria-label="اكتب هدفك بكلماتك" placeholder="مثلًا: الفاتورة تحت ٢٥ دينارًا" style="${field};height:50px">
      <button data-act="set-goal" class="btn-dark" style="height:50px;border-radius:16px;font-size:15px">${st.goal ? 'غيّر الهدف' : 'حوّله إلى خطة'}</button>
      ${!st.goal ? '' : !ui.cancelGoal
        ? `<button data-act="goal-cancel-ask" class="btn-line" style="height:46px;border-radius:16px;border-color:#C0392B;color:#C0392B;font-size:14.5px;font-weight:700">ألغِ الهدف</button>`
        : `<div style="padding:12px;border-radius:14px;background:#FDECEA;display:flex;flex-direction:column;gap:10px">
            <span style="font-size:14px;line-height:1.6">نلغي هذا الهدف؟ الوكيل يتوقّف عن العمل عليه${st.pending ? '، ويُلغى طلب الموافقة المنتظر' : ''}. الأجهزة تبقى كما هي.</span>
            <div style="display:flex;gap:8px">
              <button data-act="goal-cancel" class="btn-dark" style="flex:1;height:46px;border-radius:14px;background:#C0392B">نعم، ألغِه</button>
              <button data-act="goal-cancel-no" class="btn-line" style="flex:1;height:46px;border-radius:14px">لا</button>
            </div></div>`}
      ${plan}
    </div>
    <div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:10px">
      <button data-act="why" class="btn-line" style="height:50px;border-radius:16px;border-color:#0B0B0F;font-size:15px;font-weight:700">${ui.why.busy ? 'جارٍ التحليل…' : w ? 'أعد التحليل' : 'لماذا الفاتورة بهذا المبلغ؟'}</button>
      ${w ? `<div style="display:flex;flex-direction:column;gap:8px">
        <span style="font-size:14px;line-height:1.65">${esc(w.headline)}</span>
        ${w.causes.map(c => `<div style="padding:10px 12px;border-radius:12px;background:#F5F5F7;display:flex;flex-direction:column;gap:2px">
          <span style="font-size:13.5px;font-weight:600">${esc(c.what)}</span><span style="font-size:12.5px;line-height:1.55;color:#4A4A55">${esc(c.evidence)}</span></div>`).join('')}
        <span style="font-size:13.5px;line-height:1.6;color:#15803D">${esc(w.action)}</span>
        <span style="font-size:11.5px;color:#64646E">${esc(w.note)}</span></div>` : ''}
    </div>
    ${billCard()}
    <div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:10px">
      <button data-act="report" class="btn-line" style="height:50px;border-radius:16px;border-color:#0B0B0F;font-size:15px;font-weight:700">${rep.busy ? 'جارٍ التجهيز…' : rep.text ? 'جهّز تقريرًا جديدًا' : 'جهّز التقرير الأسبوعي'}</button>
      ${rep.text ? `<div style="white-space:pre-wrap;font-size:12.5px;line-height:1.75;padding:12px;border-radius:12px;background:#F5F5F7;max-height:220px;overflow:auto">${esc(rep.text)}</div>
        <a href="/api/sites/${WW.site}/weekly.txt" download class="btn-dark" style="height:46px;border-radius:14px;font-size:14px;display:grid;place-items:center;text-decoration:none">تنزيل الملف</a>` : ''}
    </div>`;
}

// Bill photo from the camera or the gallery. Claude reads it when there is a key; otherwise type 3 numbers.
function billCard() {
  const b = ui.bill, r = b.res, noPhoto = b.status && !b.status.photo;
  const bn = r && r.bill;
  const nums = !bn ? '' : [
    bn.kwh != null && `${fmt(bn.kwh, 0)} ك.و.س`, bn.days && `${bn.days} يوم`,
    bn.amount_jod != null && `${fmt(bn.amount_jod, 2)} دينار`,
  ].filter(Boolean).map(x => `<span style="padding:4px 10px;border-radius:999px;background:#F5F5F7;font-size:12.5px;font-weight:600">${esc(x)}</span>`).join('');
  const pick = (id, label, cap) => `<label class="btn-line" style="flex:1;height:48px;border-radius:16px;border-color:#0B0B0F;font-size:14px;display:grid;place-items:center;cursor:pointer;${noPhoto || b.busy ? 'opacity:.45;pointer-events:none' : ''}">
      ${label}<input id="${id}" type="file" ${cap ? 'accept="image/*" capture="environment"' : 'accept="image/*,application/pdf"'} hidden></label>`;
  const manual = !(b.manual || noPhoto) ? '' : `<div style="display:flex;flex-direction:column;gap:8px">
      <input id="bill-kwh" inputmode="decimal" value="${esc(b.kwh)}" placeholder="الاستهلاك (ك.و.س)" aria-label="الاستهلاك بالكيلوواط ساعة" style="${field}">
      <div style="display:flex;gap:8px">
        <input id="bill-days" inputmode="numeric" value="${esc(b.days)}" placeholder="عدد الأيام" aria-label="عدد أيام الفاتورة" style="${field};flex:1">
        <input id="bill-amount" inputmode="decimal" value="${esc(b.amount)}" placeholder="المبلغ (دينار)" aria-label="مبلغ الفاتورة بالدينار" style="${field};flex:1">
      </div>
      <button data-act="bill-manual" class="btn-dark" style="height:48px;border-radius:16px;font-size:15px">حلّل الأرقام</button></div>`;
  const result = !r ? '' : `<div style="display:flex;flex-direction:column;gap:8px">
      <div style="display:flex;flex-wrap:wrap;gap:6px">${nums}</div>
      ${r.explanation.map(x => `<span style="font-size:14px;line-height:1.65">${esc(x)}</span>`).join('')}
      ${r.checks.map(x => `<div style="padding:10px 12px;border-radius:12px;background:#F5F5F7;font-size:12.5px;line-height:1.55;color:#4A4A55">${esc(x)}</div>`).join('')}
      ${r.ideas.map(x => `<span style="font-size:13.5px;line-height:1.6;color:#15803D">• ${esc(x)}</span>`).join('')}
      <span style="font-size:11.5px;color:#64646E">${esc(r.note)}</span></div>`;
  return `
    <div style="border-radius:22px;background:#FFFFFF;padding:18px;display:flex;flex-direction:column;gap:10px">
      <span class="sub">حلّل فاتورتك من صورة</span>
      <div style="display:flex;gap:8px">${pick('bill-cam', b.busy ? 'جارٍ القراءة…' : '📷 صوّر الفاتورة', true)}${pick('bill-gal', 'صورة أو PDF', false)}</div>
      ${noPhoto ? `<span style="font-size:12.5px;line-height:1.55;color:#7A4A00">${esc(b.status.reason_ar)}</span>`
        : `<button data-act="bill-toggle-manual" style="background:none;border:none;color:#4A4A55;font-size:13px;text-decoration:underline;cursor:pointer;font-family:inherit">أو أدخل الأرقام يدويًا</button>`}
      ${b.msg ? `<span style="font-size:12.5px;line-height:1.55;color:#7A4A00">${esc(b.msg)}</span>` : ''}
      ${manual}${result}
    </div>`;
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

let recog = null;
function listen() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return;
  if (recog) { try { recog.stop(); } catch (e) { /* already stopped */ } return; }
  recog = new SR();
  recog.lang = 'ar-JO'; recog.interimResults = false; recog.maxAlternatives = 1;
  recog.onresult = e => { ui.cmd.text = e.results[0][0].transcript; parseCommand(); };
  recog.onerror = e => showError(WW.micError(e));
  recog.onend = () => { recog = null; ui.listening = false; renderAll(); };
  ui.listening = true; renderAll();
  try { recog.start(); } catch (e) { recog = null; ui.listening = false; }
}

async function parseCommand() {
  const text = ui.cmd.text.trim();
  if (!text || ui.cmd.busy) return;
  ui.cmd.busy = true; ui.cmd.msg = ''; renderAll();
  try { ui.cmd.res = await WW.post('/command/parse', { text }); } catch (e) { showError(e.message); }
  ui.cmd.busy = false; renderAll();
}

const newHandlers = {
  'set-goal': () => act(() => WW.post('/goal', { text: ui.goalText.trim() })),
  'goal-cancel-ask': () => { ui.cancelGoal = true; renderAll(); },
  'goal-cancel-no': () => { ui.cancelGoal = false; renderAll(); },
  'goal-cancel': () => { ui.cancelGoal = false; return act(() => WW.post('/goal/cancel')); },
  'cmd-parse': () => parseCommand(),
  'cmd-mic': () => listen(),
  'cmd-cancel': () => { ui.cmd.res = null; renderAll(); },
  'cmd-run': () => act(async () => {
    const r = await WW.post('/command/run', { text: ui.cmd.text });
    ui.cmd = { text: '', res: null, busy: false, msg: r.done.length ? 'تم: ' + r.done.join('، ') : 'لم يُنفَّذ شيء.' };
  }),
  'heater-suggest': async () => {
    ui.heater.busy = true; ui.heater.msg = ''; renderAll();
    try { ui.heater.res = await WW.post('/heater/suggest', { hint: ui.heater.hint }); } catch (e) { showError(e.message); }
    ui.heater.busy = false; renderAll();
  },
  'heater-apply': () => act(async () => {
    const r = ui.heater.res;
    await WW.post('/heater/apply', { device_id: r.device_id, windows: r.items.map(i => ({ on_time: i.on_time, off_time: i.off_time })) });
    ui.heater = { hint: ui.heater.hint, res: null, busy: false,
      msg: `حُفظ جدول السخّان ✓ يستهلك ≈ ${fmt(r.total.kwh, 1)} ك.و.س يوميًا (≈ ${fmt(r.total.jod, 2)} دينار، تقديري وغير مُقاس).` };
  }),
  'heater-cancel': () => { ui.heater.res = null; renderAll(); },
  why: async () => {
    ui.why.busy = true; renderAll();
    try { ui.why.res = await WW.api('GET', `/api/sites/${WW.site}/why`); } catch (e) { showError(e.message); }
    ui.why.busy = false; renderAll();
  },
  'bill-toggle-manual': () => { ui.bill.manual = !ui.bill.manual; renderAll(); },
  'bill-manual': () => {
    if (!(Number(ui.bill.kwh) > 0)) { ui.bill.msg = 'أدخل الاستهلاك بالكيلوواط ساعة (ك.و.س) من الفاتورة.'; renderAll(); return; }
    return billSend(WW.billManual(ui.bill));
  },
  report: async () => {
    ui.rep.busy = true; renderAll();
    try { ui.rep.text = await (await fetch(`/api/sites/${WW.site}/weekly.txt`)).text(); } catch (e) { showError(e.message); }
    ui.rep.busy = false; renderAll();
  },
};

document.addEventListener('input', ev => {
  const id = ev.target.id, v = ev.target.value;
  if (id === 'goal-text') ui.goalText = v;
  if (id === 'empty-min') ui.emptyMin = v;
  if (id === 'cmd-text') ui.cmd.text = v;
  if (id === 'heater-hint') ui.heater.hint = v;
  if (id === 'bill-kwh') ui.bill.kwh = v;
  if (id === 'bill-days') ui.bill.days = v;
  if (id === 'bill-amount') ui.bill.amount = v;
});
document.addEventListener('change', ev => {
  if ((ev.target.id === 'bill-cam' || ev.target.id === 'bill-gal') && ev.target.files[0]) {
    const file = ev.target.files[0];
    ev.target.value = '';
    billSend(WW.billPhoto(file));
  }
});
document.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.id === 'cmd-text') parseCommand(); });

// ---------------- safety tab ----------------

// "Tell me after the room is empty for N minutes": the user's choice, per site.
const EMPTY_MINS = [0, 1, 5, 10, 15, 30];
function emptyDelayCard() {
  const e = st.empty_delay;
  if (!e) return '';
  const cur = e.is_default ? 0 : e.minutes;
  const chip = n => `<button data-act="empty-delay" data-min="${n}" style="height:40px;padding:0 14px;border-radius:12px;border:1px solid ${cur === n ? '#0B0B0F' : '#E4E4EA'};background:${cur === n ? '#0B0B0F' : '#FFFFFF'};color:${cur === n ? '#FFFFFF' : '#0B0B0F'};font-size:14px;font-weight:700;cursor:pointer">${n ? n + ' د' : 'فورًا'}</button>`;
  return `<div class="box" style="display:flex;flex-direction:column;gap:10px">
      <span style="font-size:15px;font-weight:700">متى أنبّهك أن الغرفة فارغة؟</span>
      <span style="font-size:13px;line-height:1.6;color:#4A4A55">يصلك التنبيه فقط بعد أن تبقى الغرفة بلا حركة هذه المدة. الآن: <b>${cur ? `بعد ${fmt(cur, cur % 1 ? 1 : 0)} دقيقة` : 'فورًا (للعرض)'}</b></span>
      <div style="display:flex;flex-wrap:wrap;gap:6px">${EMPTY_MINS.map(chip).join('')}</div>
      <div style="display:flex;gap:8px;align-items:center">
        <input type="number" id="empty-min" min="0" max="120" inputmode="numeric" value="${esc(ui.emptyMin)}" placeholder="مدة أخرى" aria-label="مدة أخرى بالدقائق" style="width:110px;height:44px;border-radius:12px;border:1px solid #E4E4EA;padding:0 12px;font-size:15px">
        <span style="font-size:13px;color:#4A4A55">دقيقة</span>
        <button data-act="empty-delay-custom" class="btn-line" style="height:44px;padding:0 16px;border-radius:12px;font-size:14px">احفظ</button>
      </div>
    </div>`;
}

function safetyTab() {
  const c = st.comfort;
  const rules = [
    'لا يُطفئ الوكيل أي جهاز دون موافقتك، ويمكنك التحكم بأي جهاز يدويًا.',
    `تبقى حرارة أي غرفة مشغولة ضمن ${fmt(c.min_c)}–${fmt(c.max_c)}°.`,
    'عند أي عطل أو انقطاع تبقى الأجهزة على وضعها الطبيعي.',
    'نعرف فقط إن كانت الغرفة مشغولة أم فارغة، بلا كاميرات.',
  ];
  return `
    <div style="display:flex;flex-direction:column;gap:10px">
      ${emptyDelayCard()}
      <span class="sub">أجهزة لا نلمسها أبدًا</span>
      <div class="box" style="font-size:14px;line-height:1.7">الثلاجة وإنذار الحريق والأجهزة الطبية وإنارة الطوارئ: ممنوعة برمجيًا، حتى لو وافقت.</div>
      <span class="sub" style="padding-top:4px">قواعد البيت</span>
      ${rules.map((r, i) => `<div class="box" style="display:flex;gap:12px"><span class="mono" style="font-size:11px;color:#15803D;padding-top:3px">0${i + 1}</span><span style="font-size:14px;line-height:1.6">${r}</span></div>`).join('')}
      ${st.agent.estop
        ? `<button data-act="estop-release" class="btn-dark" style="height:58px;border-radius:20px;font-size:16px">أعد تشغيل WattWise</button>`
        : `<button data-act="estop" style="height:58px;border-radius:20px;border:none;background:#B42318;color:#fff;font-size:16px;font-weight:700;cursor:pointer">أوقف WattWise الآن</button>`}
    </div>`;
}

// ---------------- render loop ----------------

function renderAll() {
  const header = `
    <div style="display:flex;justify-content:space-between;align-items:center">
      <div style="display:flex;flex-direction:column;gap:2px">
        <span class="sub">${esc(st.site_name)}</span>
        <span style="font-size:21px;font-weight:700">${OWNER}</span>
      </div>
      <div style="width:44px;height:44px;border-radius:12px;background:#0B0B0F;display:grid;place-items:center" aria-label="WattWise"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5 12 3l9 7.5V21H3z"/><path d="M13 7.5 9 13.5h3l-1 5 4.5-6.5h-3z" fill="#A9A4F7" stroke-width="1"/></svg></div>
    </div>`;
  const body = { home: homeTab, devices: devicesTab, sched: schedTab, bill: billTab, safety: safetyTab }[ui.tab]();
  WW.render($('content'), header + body);
  WW.render($('tabs'), [['home', 'البيت'], ['devices', 'الأجهزة'], ['sched', 'الجدولة'], ['bill', 'الفاتورة'], ['safety', 'الأمان']].map(([k, label]) =>
    `<button class="tab" data-act="tab" data-k="${k}" style="color:${ui.tab === k ? '#0B0B0F' : '#A3A3AD'}"><i style="background:${ui.tab === k ? '#0B0B0F' : 'transparent'}"></i>${label}</button>`).join(''));
}

let lastPendingId = null;
async function refresh() {
  try {
    st = await WW.getState();
    WWSched.sync(st);
    // A new approval card: bring it to the front and buzz the phone (judge's phone in the demo).
    const pid = st.pending ? st.pending.id : null;
    if (pid && pid !== lastPendingId && !ui.wiz) {
      ui.tab = 'home';
      if (navigator.vibrate) { try { navigator.vibrate([250, 120, 250]); } catch (e) { /* not allowed yet */ } }
    }
    lastPendingId = pid;
    renderAll();
  } catch (e) { console.error(e); }
}
async function act(fn) {
  try { await fn(); } catch (e) { showError(e.message); }
  refresh();
}

function openWizard() {
  ui.tab = 'devices';
  ui.plugWiz = null;
  ui.wiz = { step: 0, type: null, room: null, name: '', allow: true };
  if (st) renderAll();
}
function closeWizard() {
  ui.wiz = null;
  act(() => WW.api('DELETE', `/api/sites/${WW.site}/learn`));
}

WW.onAction({
  onError: e => showError(e.message),
  ...newHandlers,
  ...WWSched.actions,
  tab: d => { ui.tab = d.k; renderAll(); },
  approve: d => act(() => WW.post(`/approvals/${d.id}/approve`)),
  'alert-act': d => act(() => WW.post(`/alerts/${d.id}/act`)),
  'alert-dismiss': d => act(() => WW.post(`/alerts/${d.id}/dismiss`)),
  reject: d => act(() => WW.post(`/approvals/${d.id}/reject`)),
  estop: () => act(() => WW.post('/estop')),
  reset: () => act(() => WW.post('/reset')),
  'estop-release': () => act(() => WW.post('/estop/release')),
  tariff: d => act(() => WW.post('/tariff', { type: d.type })),
  'empty-delay': d => act(() => WW.post('/empty-delay', { minutes: Number(d.min) })),
  'empty-delay-custom': () => {
    const n = Number(ui.emptyMin);
    if (ui.emptyMin === '' || !(n >= 0 && n <= 120)) { showError('اكتب مدة من 0 إلى 120 دقيقة.'); return; }
    act(async () => { await WW.post('/empty-delay', { minutes: n }); ui.emptyMin = ''; });
  },
  toggle: d => {
    const dev = st.devices.find(x => x.id === d.id);
    if (dev.sensitive && dev.is_on) { ui.confirmId = dev.id; renderAll(); return; }
    return act(() => WW.post(`/devices/${d.id}/toggle`, { on: !dev.is_on }));
  },
  'confirm-off': d => { ui.confirmId = null; return act(() => WW.post(`/devices/${d.id}/toggle`, { on: false, confirmed: true })); },
  'confirm-cancel': () => { ui.confirmId = null; renderAll(); },
  setpoint: d => {
    const dev = st.devices.find(x => x.id === d.id);
    return act(() => WW.post(`/devices/${d.id}/setpoint`, { value: dev.setpoint + Number(d.delta) }));
  },
  'open-wiz': openWizard,
  'wiz-type': d => { ui.wiz.type = d.k; renderAll(); },
  'wiz-room': d => { ui.wiz.room = d.id; renderAll(); },
  'wiz-allow': () => { ui.wiz.allow = !ui.wiz.allow; renderAll(); },
  'wiz-learn': () => act(() => WW.post('/learn', { kind: ui.wiz.type })),
  'wiz-back': () => { if (ui.wiz.step === 0) closeWizard(); else { ui.wiz.step--; renderAll(); } },
  'wiz-next': () => {
    const z = ui.wiz, byLabel = st.source === 'device' && !st.online;
    const learned = byLabel ? Number(z.labelW) >= 1 : st.learn && st.learn.status === 'done' && st.learn.learned_w > 0;
    if (![!!z.type, !!z.room, learned, true][z.step]) return;
    if (z.step < 3) { z.step++; renderAll(); return; }
    const t = TYPES.find(x => x.k === z.type);
    const roomName = (st.rooms.find(r => r.id === z.room) || {}).name || '';
    const name = z.name.trim() || (t.label.split(' / ')[0] + ' ' + roomName);
    return act(async () => {
      await WW.post('/devices', { kind: z.type, room: z.room, name, allow: z.allow, label_w: byLabel ? Number(z.labelW) : null });
      ui.wiz = null;
    });
  },
});
document.addEventListener('input', ev => {
  if (ev.target.id === 'wiz-name' && ui.wiz) ui.wiz.name = ev.target.value;
  if (ev.target.id === 'wiz-w' && ui.wiz) ui.wiz.labelW = ev.target.value;
});
WW.onAction(WW.swapActions(async msg => { await refresh(); showError(msg); }));
window.addEventListener('message', ev => {
  if (ev.origin === location.origin && ev.data && ev.data.type === 'open-wizard') openWizard();
});

WW.billStatus().then(x => { ui.bill.status = x; }).catch(() => {});
WWSched.init({ rerender: () => st && renderAll(), refresh, toast: showError });
refresh();
setInterval(refresh, 1000);
