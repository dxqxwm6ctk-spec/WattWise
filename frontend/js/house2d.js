/* WattWise interactive house: the flat "plan" view (2D), the light alternative to the 3D scene.

   Same data as the 3D view (one /state call): every room is a tile, every device a round icon
   with its name and watts, and a dashed power line runs from the meter to each running device.
   The line moves faster when the device uses more power. Colours keep their meaning:
     lavender = power flow, amber = waiting for your approval (or a pump running too long),
     red tile = waste, blue = water (roof tank).
   Click a room or a device to open it in the side panel (same actions as the 3D view).
   Pure SVG, no library: it works offline and on weak laptops and phones. */

const CELL_W = 360, CELL_H = 270, GAP = 0, PAD = 24;

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const watts = w => w >= 1000 ? `${(w / 1000).toFixed(1)} kW` : `${Math.round(w)} W`;

// Same column rule as the 3D view, so both views put the rooms in the same places.
function columns(n, narrow) {
  if (narrow) return Math.min(n, 2);
  return n <= 3 ? n : n <= 9 ? 3 : 4;   // 8 tiles -> 3 x 3, 10 -> 4 x 3
}

export function renderPlan(st, opts) {
  const { pendingDevice, room: selRoom, device: selDev, icon, narrow, kindName = {} } = opts;
  // The roof (water tank) is the last tile, so the plan stays compact.
  const rooms = [...st.rooms.filter(r => r.id !== 'roof'), ...st.rooms.filter(r => r.id === 'roof')];
  const cols = columns(rooms.length, narrow);
  const rows = Math.ceil(rooms.length / cols);
  const top = PAD;
  // One room (the lab): a wide tile, and the meter sits under it so its lines never cross the names.
  const single = rooms.length === 1;
  const cellW = single ? CELL_W * 2 : CELL_W;
  const W = PAD * 2 + cols * cellW, H = top + rows * CELL_H + PAD + (single ? 130 : 0);

  // Room tiles, right to left (Arabic reading order).
  const pos = {};
  rooms.forEach((r, i) => {
    const c = i % cols, row = Math.floor(i / cols);
    pos[r.id] = { x: PAD + (cols - 1 - c) * (cellW + GAP), y: top + row * (CELL_H + GAP), w: cellW, h: CELL_H, roof: r.id === 'roof' };
  });

  // The meter sits on the line between the first two rows (or under a single row), in the middle.
  const meter = { x: W / 2, y: single ? top + CELL_H + 80 : rows > 1 ? top + CELL_H : top + CELL_H - 40 };

  const pumps = st.pumps || [];
  const devs = [];
  for (const r of st.rooms) {
    const p = pos[r.id]; if (!p) continue;
    const list = st.devices.filter(d => d.room === r.id);
    const perRow = Math.min(list.length, p.roof || single ? 5 : 3) || 1;
    list.forEach((d, i) => {
      const k = i % perRow, line = Math.floor(i / perRow), lines = Math.ceil(list.length / perRow);
      const x = p.roof ? p.x + p.w - 90 - k * 100 : p.x + p.w * (k + 1) / (perRow + 1);
      const y = p.y + 128 + line * 100 - (lines - 1) * 34;
      const pump = d.kind === 'pump' && pumps.find(x => x.id === d.id);
      const waiting = pendingDevice === d.id || !!(pump && pump.over);
      devs.push({ d, x, y, waiting, pump });
    });
  }

  // Power lines: meter -> along the meter's row line -> up/down to the device. Only running devices.
  const lines = devs.filter(v => v.d.is_on).map(v => {
    const w = v.d.kind === 'ev' && st.ev ? st.ev.power_w : v.d.est_w;
    const speed = Math.max(0.35, 2.4 - Math.min(2, (w || 0) / 1500));   // seconds per dash cycle: faster = more power
    // devices above the meter's line are reached from below, the others from above
    const end = v.y < meter.y ? v.y + 31 : v.y - 31;
    const path = `M${meter.x} ${meter.y} H${v.x.toFixed(1)} V${end.toFixed(1)}`;
    return `<path class="pl ${v.waiting ? 'wait' : ''}" d="${path}" style="animation-duration:${speed.toFixed(2)}s"/>`;
  }).join('');

  // Water: the roof tank fills from the pump(s).
  const water = devs.filter(v => v.d.kind === 'pump').map(v =>
    `<path class="wl${v.d.is_on ? ' on' : ''}" d="M${v.x - 30} ${v.y} H${pos.roof ? pos.roof.x + 100 : v.x - 60}"/>`).join('');

  const tiles = st.rooms.map(r => {
    const p = pos[r.id]; if (!p) return '';
    const cls = ['tile', r.waste ? 'waste' : '', selRoom === r.id ? 'sel' : '', p.roof ? 'roof' : ''].join(' ');
    const name = r.waste ? `${r.name} · هدر` : r.name;
    const meta = p.roof ? '' : [r.occupied == null ? '' : r.occupied ? 'مشغولة' : 'فارغة', r.temp_c == null ? '' : `${r.temp_c.toFixed(1)}°`]
      .filter(Boolean).join(' · ');
    return `<g class="${cls}" data-act="room" data-id="${esc(r.id)}" role="button" tabindex="0" aria-label="${esc(r.name)}">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="14"/>
        <text class="t-name" x="${p.x + p.w - 20}" y="${p.y + 36}" style="text-anchor:start">${esc(name)}</text>
        ${meta ? `<text class="t-meta" x="${p.x + p.w - 20}" y="${p.y + 60}" style="text-anchor:start">${esc(meta)} · ${watts(r.power_w)}</text>` : ''}
        ${r.window_open ? `<line class="win" x1="${p.x}" y1="${p.y + 60}" x2="${p.x}" y2="${p.y + p.h - 60}"/>` : ''}
      </g>`;
  }).join('');

  const tank = pos.roof ? (() => {
    const p = pos.roof, full = pumps.some(x => x.over);
    return `<g class="tank${full ? ' full' : ''}"><rect x="${p.x + 30}" y="${p.y + 88}" width="70" height="84" rx="10"/>
      <rect class="lvl" x="${p.x + 34}" y="${p.y + 120}" width="62" height="48" rx="7"/>
      <text class="t-meta" x="${p.x + 65}" y="${p.y + 196}">الخزان</text></g>`;
  })() : '';

  const nodes = devs.map(({ d, x, y, waiting, pump }) => {
    const locked = d.tier === 'T2';
    const on = d.is_on;
    const room = st.rooms.find(r => r.id === d.room);
    let name = room && d.name.endsWith(' ' + room.name) ? d.name.slice(0, -room.name.length - 1) : d.name;
    // Long names collide in a small tile: show the kind ("مكيّف") and keep the full name for screen readers.
    if (name.length > 11) name = kindName[d.kind] || name.slice(0, 10) + '…';
    const label = `${d.name}: ${locked ? 'محمي' : on ? 'يعمل' : 'مطفأ'}`;
    const sub = locked ? 'محمي' : !on ? 'مطفأ' : watts(d.kind === 'ev' && st.ev ? st.ev.power_w : d.est_w);
    const timer = pump && pump.running_min != null
      ? `<text class="t-timer${pump.over ? ' over' : ''}" x="${x}" y="${y + 98}" direction="ltr">${Math.floor(pump.running_min)}:${String(Math.floor((pump.running_min % 1) * 60)).padStart(2, '0')}</text>` : '';
    const cls = ['dev', on ? 'on' : 'off', waiting ? 'wait' : '', locked ? 'lock' : '', selDev === d.id ? 'sel' : ''].join(' ');
    return `<g class="${cls}" data-act="device" data-id="${esc(d.id)}" role="button" tabindex="0" aria-label="${esc(label)}">
        ${waiting ? `<circle class="halo" cx="${x}" cy="${y}" r="39"/>` : ''}
        <circle class="disc" cx="${x}" cy="${y}" r="31"/>
        <svg x="${x - 18}" y="${y - 18}" width="36" height="36" viewBox="0 0 48 48">${icon(d.kind, on)}</svg>
        ${locked ? `<text class="t-lock" x="${x + 26}" y="${y - 22}">🔒</text>` : ''}
        <text class="t-dev" x="${x}" y="${y + 54}">${esc(name)}</text>
        <text class="t-sub" x="${x}" y="${y + 75}" direction="ltr">${esc(sub)}</text>${timer}
      </g>`;
  }).join('');

  // The meter: a bolt and the live total inside one circle (no label to collide with the rooms).
  const meterNode = `<g class="meter2d" data-act="meter" role="button" tabindex="0" aria-label="العدّاد الرئيسي">
      <circle cx="${meter.x}" cy="${meter.y}" r="44"/>
      <path d="M${meter.x + 3} ${meter.y - 30} l-10 17 h8 l-4 12 l12 -18 h-8 z"/>
      <text class="t-meter" x="${meter.x}" y="${meter.y + 22}" direction="ltr">${st.meter.power_w == null ? '—' : watts(st.meter.power_w)}</text>
    </g>`;

  return `<svg class="plan2d" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMin meet" role="img" aria-label="مخطّط البيت: الغرف والأجهزة وخطوط الطاقة من العدّاد">
    ${tiles}${tank}${water}${lines}${meterNode}${nodes}
  </svg>`;
}
