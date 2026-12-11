"""Savings report: one self-contained HTML page (print it to PDF from the browser).

Everything in it comes from the database: the M&V result, the meter-verified
actions, every approval request and the audit log. No number is typed by hand.
"""

import html
import time

from backend import actions, billing, config, db, mv

STATUS_AR = {
    "approved": "وافقت ✓", "rejected": "رفضت", "expired": "دون رد (لم نفعل شيئًا)",
    "blocked": "منعه حارس السياسات", "cancelled": "أُلغي", "skipped": "قرّر الوكيل عدم السؤال", "pending": "بانتظار",
}


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _num(x, digits=2) -> str:
    return "—" if x is None else f"{x:,.{digits}f}"


def _chart(series: list[dict]) -> str:
    """Inline SVG: measured power vs the baseline model, per interval."""
    pts = [s for s in series if s["actual_w"] is not None]
    if len(pts) < 2:
        return '<p class="muted">لا توجد بيانات كافية للرسم بعد.</p>'
    w, h, pad = 900, 260, 36
    vals = [p["actual_w"] for p in pts] + [p["baseline_w"] for p in pts if p["baseline_w"] is not None]
    vmax = max(vals) * 1.1 or 1
    x = lambda i: pad + i * (w - 2 * pad) / (len(pts) - 1)
    y = lambda v: h - pad - v / vmax * (h - 2 * pad)
    actual = " ".join(f"{x(i):.1f},{y(p['actual_w']):.1f}" for i, p in enumerate(pts))
    base = " ".join(f"{x(i):.1f},{y(p['baseline_w']):.1f}" for i, p in enumerate(pts) if p["baseline_w"] is not None)
    switch = next((i for i, p in enumerate(pts) if p["period"] != "baseline"), None)
    marks = []
    if switch is not None:
        marks.append(f'<line x1="{x(switch):.1f}" y1="{pad - 10}" x2="{x(switch):.1f}" y2="{h - pad}" '
                     f'stroke="#7A4A00" stroke-dasharray="4 4"/>'
                     f'<text x="{x(switch) - 4:.1f}" y="{pad - 14}" font-size="12" fill="#7A4A00" text-anchor="end">'
                     f'أول إجراء وافقت عليه</text>')
    step = max(1, len(pts) // 8)
    labels = "".join(f'<text x="{x(i):.1f}" y="{h - pad + 18}" font-size="11" fill="#64646E" text-anchor="middle">'
                     f'{_e(p["label"])}</text>' for i, p in enumerate(pts) if i % step == 0)
    grid = "".join(f'<line x1="{pad}" y1="{y(vmax * k / 4):.1f}" x2="{w - pad}" y2="{y(vmax * k / 4):.1f}" stroke="#EFEFF3"/>'
                   f'<text x="{pad - 6}" y="{y(vmax * k / 4) + 4:.1f}" font-size="10" fill="#A3A3AD" text-anchor="end">'
                   f'{vmax * k / 4 / 1000:.1f}</text>' for k in range(5))
    return f'''<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="الاستهلاك المقاس مقابل خط الأساس" direction="ltr">
  {grid}{labels}{"".join(marks)}
  <polyline points="{base}" fill="none" stroke="#A3A3AD" stroke-width="2" stroke-dasharray="6 4"/>
  <polyline points="{actual}" fill="none" stroke="#0B0B0F" stroke-width="2.5"/>
</svg>
<div class="legend"><span><i style="background:#0B0B0F"></i>المقاس بالعدّاد (kW)</span>
<span><i style="background:#A3A3AD"></i>خط الأساس: المتوقّع دون الوكيل</span></div>'''


def build(conn, site: str) -> str:
    actions.require_site(site)
    cfg = config.load_sites()[site]
    r = mv.compute(conn, site)
    goal = actions.active_goal(conn, site)
    tariff = config.load_tariff()
    ttype = db.get_state(conn, f"tariff_type:{site}", tariff["default_type"])
    meter = db.latest_meter(conn, site) or {}
    price = billing.marginal_price(meter.get("energy_kwh") or 0.0, tariff, ttype)
    saved_kwh = db.get_state(conn, f"saved_wh:{site}", 0.0) / 1000
    co2 = billing.co2_factor()

    names = {d["id"]: d["name"] for d in db.devices(conn, site)}
    apps = db.rows(conn.execute("SELECT * FROM approvals WHERE site=? ORDER BY id", (site,)))
    counts: dict[str, int] = {}
    for a in apps:
        counts[a["status"]] = counts.get(a["status"], 0) + 1
    log = db.rows(conn.execute("SELECT clock, tier, actor, message FROM audit_log WHERE site=? ORDER BY id DESC LIMIT 40",
                               (site,)))

    if r["status"] == "ok":
        mv_main = f'<div class="big">{_num(r["saved_kwh"], 2)} <small>ك.و.س</small></div>'
        mv_sub = (f'± {_num(r["saved_band_kwh"], 2)} ك.و.س (تقريبًا ٩٥٪) · {_num(r["saved_pct"], 1)}٪ من خط الأساس · '
                  f'≈ {_num(r["saved_jod"], 3)} دينار · CO₂: {"—" if r["saved_co2_kg"] is None else _num(r["saved_co2_kg"], 2) + " كغ"}')
    else:
        mv_main = '<div class="big">—</div>'
        mv_sub = _e(r["message_ar"])

    m = r.get("model")
    model_rows = "" if not m else f'''
      <tr><td>عدد الفترات بخط الأساس</td><td>{m["n"]} × {r["interval_min"]} دقيقة</td><td>≥ {mv.MIN_BASELINE_INTERVALS}</td></tr>
      <tr><td>CV(RMSE)</td><td>{_num(m["cv_rmse_pct"], 2)}٪</td><td>≤ {mv.CV_RMSE_MAX:g}٪</td></tr>
      <tr><td>NMBE</td><td>{_num(m["nmbe_pct"], 2)}٪</td><td>بين ±{mv.NMBE_MAX:g}٪</td></tr>
      <tr><td>R²</td><td>{_num(m["r2"], 3)}</td><td>للمعلومية</td></tr>
      <tr><td>النتيجة</td><td colspan="2">{"النموذج مقبول ✓" if m["passes"] else "النموذج غير مقبول، فلا رقم للتوفير"}</td></tr>'''

    action_rows = "".join(
        f'<tr><td>{_e(names.get(a["device_id"], a["device_id"]))}</td><td>{_e(STATUS_AR.get(a["status"], a["status"]))}</td>'
        f'<td>{_num(a["power_before"], 0) if a["power_before"] else "—"}</td>'
        f'<td>{_num(a["power_after"], 0) if a["power_after"] else "—"}</td>'
        f'<td>{_num(a["power_before"] - a["power_after"], 0) if a["power_before"] and a["power_after"] is not None else "—"}</td></tr>'
        for a in apps) or '<tr><td colspan="5" class="muted">لا توجد طلبات بعد.</td></tr>'
    log_rows = "".join(f'<tr><td>{_e(x["clock"])}</td><td>{_e(x["tier"])}</td><td>{_e(x["message"])}</td></tr>' for x in log)
    synthetic = cfg["source"] == "simulator"
    now = db.site_clock(conn, site)

    return f'''<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>تقرير التوفير · WattWise</title>
<link rel="stylesheet" href="/css/fonts.css">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<style>
  /* Same palette and font as the app and the dashboard. Prints on A4. */
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "IBM Plex Sans Arabic", system-ui, "Segoe UI", Tahoma, sans-serif; color: #43434B; background: #F5F5F7; margin: 0; padding: 28px 16px; line-height: 1.6; }}
  main {{ max-width: 920px; margin: 0 auto; background: #fff; border: 1px solid #E6E6EC; border-radius: 20px; padding: 32px 36px; }}
  h1 {{ font-size: 26px; margin: 0; color: #0B0B0F; }} h2 {{ font-size: 17px; margin: 30px 0 10px; color: #0B0B0F; }}
  .n {{ direction: ltr; unicode-bidi: isolate; font-variant-numeric: tabular-nums; }}
  .top {{ display: flex; align-items: center; gap: 14px; padding-bottom: 16px; border-bottom: 2px solid #0B0B0F; }}
  .top .t {{ flex: 1; }}
  .logo {{ width: 44px; height: 44px; border-radius: 12px; background: #0B0B0F; display: grid; place-items: center; flex: none; }}
  .brand {{ font-weight: 700; color: #0B0B0F; direction: ltr; }}
  .muted {{ color: #64646E; font-size: 13.5px; }}
  .badge {{ display: inline-block; padding: 3px 12px; border-radius: 999px; background: #EFEFF3; color: #43434B; font-size: 12.5px; font-weight: 600; }}
  .badge.real {{ background: #E7F8EE; color: #15803D; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }}
  .card {{ border: 1px solid #E6E6EC; border-radius: 16px; padding: 14px 16px; break-inside: avoid; }}
  .card.money {{ background: #111116; border-color: #111116; color: #C8C8D2; }}
  .card.money h3, .card.money .muted {{ color: #B4B4BE; }} .card.money .big {{ color: #4ADE80; }} .card.money .big small {{ color: #B4B4BE; }}
  .card h3 {{ margin: 0 0 6px; font-size: 13px; color: #64646E; font-weight: 600; }}
  .big {{ font-size: 30px; font-weight: 700; color: #0B0B0F; direction: ltr; text-align: right; font-variant-numeric: tabular-nums; }} .big small {{ font-size: 14px; color: #64646E; font-weight: 500; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  td, th {{ border-bottom: 1px solid #E6E6EC; padding: 7px 6px; text-align: right; vertical-align: top; }}
  th {{ color: #64646E; font-weight: 600; border-bottom: 1.5px solid #0B0B0F; }}
  tr {{ break-inside: avoid; }}
  .legend {{ display: flex; gap: 18px; font-size: 12px; color: #64646E; }} .legend i {{ display: inline-block; width: 16px; height: 3px; margin-left: 6px; vertical-align: middle; }}
  ul {{ line-height: 1.8; padding-right: 20px; font-size: 13.5px; }}
  .print {{ height: 44px; padding: 0 18px; border-radius: 12px; border: 0; background: #0B0B0F; color: #fff; font: 600 14px "IBM Plex Sans Arabic", sans-serif; cursor: pointer; }}
  @media print {{
    body {{ background: #fff; padding: 0; }} main {{ border: 0; border-radius: 0; padding: 0; max-width: none; }}
    .print {{ display: none; }} h2 {{ break-after: avoid; }}
    .card.money {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  }}
</style></head>
<body><main>
  <div class="top">
    <div class="logo"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5 12 3l9 7.5V21H3z"/><path d="M13 7.5 9 13.5h3l-1 5 4.5-6.5h-3z" fill="#A9A4F7" stroke-width="1"/></svg></div>
    <div class="t"><h1>تقرير التوفير</h1>
      <div class="muted">{_e(cfg["name"])} · ساعة الموقع <span class="n">{_e(now)}</span> · تاريخ الطباعة <span class="n">{_e(time.strftime("%Y-%m-%d %H:%M"))}</span></div></div>
    <span class="brand">WattWise</span>
    <button class="print" onclick="window.print()">اطبع / احفظ PDF</button>
  </div>
  <p>{'<span class="badge">بيانات تركيبية من المحاكي (synthetic)، وليست قياسات حقيقية</span>' if synthetic else '<span class="badge real">قراءات حقيقية من ESP32 + PZEM</span>'}</p>
  <p><b style="color:#0B0B0F">الهدف:</b> {_e(goal["text"]) if goal else '<span class="muted">لا يوجد هدف</span>'}</p>

<h2>الخلاصة</h2>
  <div class="cards">
    <div class="card money"><h3>التوفير المُقاس (إجراءات أكّدها العدّاد)</h3><div class="big">{_num(saved_kwh * price, 3)} <small>JD</small></div>
      <div class="muted"><span class="n">{_num(saved_kwh, 2)} kWh</span> · بسعر شريحتك <span class="n">{_num(price, 3)} JD/kWh</span> · CO₂: {"—" if co2 is None else '<span class="n">' + _num(saved_kwh * co2, 2) + " kg</span>"}</div></div>
    <div class="card"><h3>التوفير حسب M&amp;V (مقارنة بخط الأساس المعدّل)</h3>{mv_main}<div class="muted">{mv_sub}</div></div>
    <div class="card"><h3>طلبات الموافقة</h3>
      <div>وافقت: <b>{counts.get("approved", 0)}</b> · رفضت: <b>{counts.get("rejected", 0)}</b> · دون ردّ: <b>{counts.get("expired", 0)}</b></div>
      <div class="muted">منعها حارس السياسات: {counts.get("blocked", 0)} · قرّر الوكيل عدم السؤال: {counts.get("skipped", 0)}</div></div>
  </div>

  <h2>الاستهلاك المقاس مقابل خط الأساس</h2>
  {_chart(r["series"])}

  <h2>جودة نموذج خط الأساس</h2>
  {'<table><tr><th>المقياس</th><th>القيمة</th><th>الحد (ASHRAE Guideline 14)</th></tr>' + model_rows + '</table>' if m else '<p class="muted">' + _e(r["message_ar"]) + '</p>'}

  <h2>كل الطلبات ونتيجتها</h2>
  <table><tr><th>الجهاز</th><th>القرار</th><th>قبل (واط)</th><th>بعد (واط)</th><th>الفرق المقاس</th></tr>{action_rows}</table>

  <h2>سجل القرارات (آخر ٤٠)</h2>
  <table><tr><th>الوقت</th><th>المستوى</th><th>الرسالة</th></tr>{log_rows}</table>

  <h2>المنهجية وملاحظات الشفافية</h2>
  <ul>
    <li>خط الأساس = نموذج انحدار (Ridge) يتوقّع الاستهلاك من الساعة ونسبة الغرف المشغولة ومعدّل الحرارة، مُدرَّب على الفترة التي سبقت أول إجراء وافقت عليه (وفق نهج IPMVP Option C). التوفير = خط الأساس المعدّل − المقاس.</li>
    <li>لا نعرض رقم توفير إلا إذا كان النموذج مقبولًا والبيانات كافية، ويُعرض التوفير السالب كما هو.</li>
    <li>الهامش ± تقريبي (بافتراض أخطاء مستقلة بين الفترات).</li>
    <li>لا يُحسب التوفير من الإجراءات إلا بعد أن يؤكّد العدّاد الانخفاض.</li>
    <li>القيمة بالدينار = قيمة الطاقة بسعر الشريحة الحالية، دون الدعم أو الرسوم. يجب التحقق من شرائح التعرفة من فاتورة حقيقية.</li>
    <li>{"معامل CO₂ لم يُحدَّد بعد من مصدر رسمي، لذا يظهر «—»." if co2 is None else "معامل CO₂ للأردن: " + _num(co2, 3) + " كغ/ك.و.س (IFI Dataset of Default Grid Factors، UNFCCC)."}</li>
    <li>نسبة الـ 15٪ هدف تصميمي، وليست نتيجة.</li>
  </ul>
</main></body></html>'''
