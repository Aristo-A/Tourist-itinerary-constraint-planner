// Shared UI helpers, Timeline Gantt renderer, Leaflet Route Map, and SVG Graph view

window.showToast = function (message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;

  const palette = {
    success: "bg-emerald-600 text-white",
    error: "bg-rose-600 text-white",
    info: "bg-slate-900 text-white",
  };
  const el = document.createElement("div");
  el.className = `pointer-events-auto px-4 py-2.5 rounded-xl shadow-lg text-sm font-medium flex items-center gap-2 transition-all duration-300 ${palette[type] || palette.info}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.classList.add("opacity-0", "translate-y-2");
    setTimeout(() => el.remove(), 300);
  }, 3000);
};

window.renderGanttTimeline = function (containerId, result) {
  const container = document.getElementById(containerId);
  if (!container || !result) return;

  const stops = result.itinerary || [];
  const c = result.constraints || {};
  const totalMins = Math.max(60, c.total_available_mins || 450);

  if (stops.length === 0) {
    container.innerHTML = `
      <div class="py-10 text-center text-slate-500 text-sm bg-slate-50 rounded-xl border border-dashed border-slate-300">
        No attractions fit within the configured constraints (${c.start_time} – ${c.end_limit}).
        Try extending available hours or reviewing the Skip Audit table below.
      </div>`;
    return;
  }

  // Parse HH:MM to minutes from midnight for ruler ticks
  const parseMins = (hhmm) => {
    const [h, m] = (hhmm || "00:00").split(":").map(Number);
    return h * 60 + m;
  };
  const fmtMins = (m) => {
    const hh = Math.floor(m / 60) % 24;
    const mm = m % 60;
    return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
  };

  const startAbs = parseMins(c.start_time);

  // Build hourly tick markers
  const ticks = [];
  for (let offset = 0; offset <= totalMins; offset += 60) {
    const pct = (offset / totalMins) * 100;
    ticks.push({ pct, label: fmtMins(startAbs + offset) });
  }
  if (totalMins % 60 !== 0) {
    ticks.push({ pct: 100, label: c.end_limit });
  }

  // Build horizontal segments
  const segments = [];
  stops.forEach((s) => {
    let cursor = s.depart_offset_mins;
    if (s.travel_mins > 0) {
      segments.push({
        kind: "transit",
        left: (cursor / totalMins) * 100,
        width: (s.travel_mins / totalMins) * 100,
        label: `${s.travel_mins}m`,
        title: `Transit: ${s.from_location} → ${s.name} (${s.travel_mins}m, ${s.depart_time}–${s.arrival_time})`,
      });
      cursor += s.travel_mins;
    }
    if (s.wait_mins > 0) {
      segments.push({
        kind: "wait",
        left: (cursor / totalMins) * 100,
        width: (s.wait_mins / totalMins) * 100,
        label: `${s.wait_mins}m`,
        title: `Wait for opening: ${s.name} opens at ${s.open_time} (${s.wait_mins}m wait)`,
      });
      cursor += s.wait_mins;
    }
    segments.push({
      kind: "visit",
      left: (cursor / totalMins) * 100,
      width: (s.visit_duration_mins / totalMins) * 100,
      label: `#${s.order} ${s.name}`,
      title: `Stop #${s.order}: ${s.name} (${s.visit_start}–${s.visit_end}, ${s.visit_duration_mins}m, Priority ${s.priority})`,
    });
    cursor += s.visit_duration_mins;

    if (s.buffer_mins > 0 && cursor < totalMins) {
      const clampedBuffer = Math.min(s.buffer_mins, totalMins - cursor);
      if (clampedBuffer > 0) {
        segments.push({
          kind: "buffer",
          left: (cursor / totalMins) * 100,
          width: (clampedBuffer / totalMins) * 100,
          label: "",
          title: `Buffer after ${s.name} (${s.buffer_mins}m)`,
        });
      }
    }
  });

  const lunch = result.lunch_break;
  if (lunch && lunch.duration_mins > 0) {
    if (lunch.wait_mins > 0) {
      const waitLeft = Math.max(0, lunch.start_offset_mins - lunch.wait_mins);
      segments.push({
        kind: "wait",
        left: (waitLeft / totalMins) * 100,
        width: (lunch.wait_mins / totalMins) * 100,
        label: `${lunch.wait_mins}m`,
        title: `Wait for lunch window (${lunch.wait_mins}m until ${lunch.start_time})`,
      });
    }
    segments.push({
      kind: "lunch",
      left: (lunch.start_offset_mins / totalMins) * 100,
      width: (lunch.duration_mins / totalMins) * 100,
      label: `Lunch (${lunch.duration_mins}m)`,
      title: `Lunch Break: ${lunch.start_time}–${lunch.end_time} (${lunch.duration_mins}m at ${lunch.location})`,
    });
  }

  const colorMap = {
    transit: "bg-sky-400 text-white border-r border-white/40",
    wait: "bg-amber-400 text-amber-950 border-r border-white/40",
    visit: "bg-indigo-600 text-white border-r border-white/40 shadow-sm",
    lunch: "bg-emerald-500 text-white border-r border-white/40 shadow-sm",
    buffer: "bg-slate-300 text-slate-700 border-r border-white/40",
  };

  const trackHtml = segments
    .map((seg) => {
      const showText = seg.width > 6;
      return `<div
        class="absolute top-1.5 bottom-1.5 rounded-md flex items-center justify-center px-1.5 text-[11px] font-semibold overflow-hidden whitespace-nowrap cursor-help transition-transform hover:scale-[1.02] hover:z-10 ${colorMap[seg.kind]}"
        style="left:${seg.left.toFixed(2)}%; width:${Math.max(seg.width, 0.8).toFixed(2)}%;"
        title="${seg.title.replace(/"/g, "&quot;")}">
        ${showText ? `<span class="truncate">${seg.label}</span>` : ""}
      </div>`;
    })
    .join("");

  const ticksHtml = ticks
    .map(
      (t) => `
      <div class="absolute top-0 bottom-0 border-l border-slate-200/90 pointer-events-none" style="left:${t.pct.toFixed(2)}%">
        <span class="absolute -bottom-5 -translate-x-1/2 text-[10px] font-mono text-slate-500">${t.label}</span>
      </div>`
    )
    .join("");

  container.innerHTML = `
    <div class="relative h-14 bg-slate-100 rounded-xl border border-slate-200/80 overflow-visible mb-7">
      ${ticksHtml}
      ${trackHtml}
    </div>
    <div class="flex flex-wrap items-center gap-4 text-xs text-slate-600 pt-1">
      <span class="inline-flex items-center gap-1.5"><span class="w-3 h-3 rounded bg-indigo-600 inline-block"></span> Active Visit</span>
      <span class="inline-flex items-center gap-1.5"><span class="w-3 h-3 rounded bg-emerald-500 inline-block"></span> Lunch Break</span>
      <span class="inline-flex items-center gap-1.5"><span class="w-3 h-3 rounded bg-sky-400 inline-block"></span> Transit</span>
      <span class="inline-flex items-center gap-1.5"><span class="w-3 h-3 rounded bg-amber-400 inline-block"></span> Early Wait</span>
      <span class="inline-flex items-center gap-1.5"><span class="w-3 h-3 rounded bg-slate-300 inline-block"></span> Buffer</span>
    </div>
  `;
};

window.renderRouteMap = function (mapElementId, result) {
  const el = document.getElementById(mapElementId);
  if (!el || typeof L === "undefined" || !result) return null;

  const stops = result.itinerary || [];
  const skipped = result.skipped || [];
  const c = result.constraints || {};

  const map = L.map(mapElementId, { scrollWheelZoom: true, zoomControl: true });
  L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
    attribution: "&copy; OpenStreetMap &copy; CARTO",
    maxZoom: 19,
  }).addTo(map);

  const boundsPts = [];
  const routeCoords = [];

  // Starting Hub Marker
  if (c.start_hub_lat != null && c.start_hub_lng != null) {
    const hubPt = [c.start_hub_lat, c.start_hub_lng];
    boundsPts.push(hubPt);
    routeCoords.push(hubPt);

    const hubIcon = L.divIcon({
      className: "route-badge-icon",
      html: `<div class="w-8 h-8 rounded-full bg-teal-600 text-white border-2 border-white shadow-md flex items-center justify-center text-xs font-bold">HUB</div>`,
      iconSize: [32, 32],
      iconAnchor: [16, 16],
    });
    L.marker(hubPt, { icon: hubIcon })
      .addTo(map)
      .bindPopup(`<strong>Starting Hub:</strong> ${c.start_hub}<br><span class="text-xs">Depart ${c.start_time}</span>`);
  }

  // Visited Stops
  stops.forEach((s) => {
    if (s.lat == null || s.lng == null) return;
    const pt = [s.lat, s.lng];
    boundsPts.push(pt);
    routeCoords.push(pt);

    const stopIcon = L.divIcon({
      className: "route-badge-icon",
      html: `<div class="w-7 h-7 rounded-full bg-indigo-600 text-white border-2 border-white shadow-md flex items-center justify-center text-xs font-bold">${s.order}</div>`,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
    });

    L.marker(pt, { icon: stopIcon })
      .addTo(map)
      .bindPopup(
        `<div class="text-xs leading-relaxed">
          <div class="font-bold text-indigo-700">#${s.order} ${s.name}</div>
          <div>Visit: <b>${s.visit_start} – ${s.visit_end}</b> (${s.visit_duration_mins}m)</div>
          <div>Transit: ${s.travel_mins}m from ${s.from_location}</div>
          <div>Priority: ${"★".repeat(s.priority)}</div>
        </div>`
      );
  });

  // Polyline & Edge Duration Badges
  if (routeCoords.length > 1) {
    L.polyline(routeCoords, {
      color: "#4f46e5",
      weight: 3.5,
      opacity: 0.85,
      dashArray: "6, 6",
    }).addTo(map);

    for (let i = 0; i < stops.length; i++) {
      const s = stops[i];
      if (s.lat == null || s.lng == null) continue;
      let prevPt = null;
      if (i === 0 && c.start_hub_lat != null && c.start_hub_lng != null) {
        prevPt = [c.start_hub_lat, c.start_hub_lng];
      } else if (i > 0 && stops[i - 1].lat != null && stops[i - 1].lng != null) {
        prevPt = [stops[i - 1].lat, stops[i - 1].lng];
      }
      if (prevPt) {
        const midLat = (prevPt[0] + s.lat) / 2;
        const midLng = (prevPt[1] + s.lng) / 2;
        const badgeIcon = L.divIcon({
          className: "route-badge-icon",
          html: `<div class="px-1.5 py-0.5 rounded-full bg-white/95 border border-indigo-200 text-indigo-700 text-[10px] font-mono font-semibold shadow-sm whitespace-nowrap">${s.travel_mins}m</div>`,
          iconSize: [36, 18],
          iconAnchor: [18, 9],
        });
        L.marker([midLat, midLng], { icon: badgeIcon, interactive: false }).addTo(map);
      }
    }
  }

  // Skipped Attractions (grayed out)
  skipped.forEach((sk) => {
    if (sk.lat == null || sk.lng == null) return;
    const pt = [sk.lat, sk.lng];
    boundsPts.push(pt);
    const skipIcon = L.divIcon({
      className: "route-badge-icon",
      html: `<div class="w-6 h-6 rounded-full bg-slate-300 text-slate-600 border-2 border-white shadow flex items-center justify-center text-[10px] font-bold">✕</div>`,
      iconSize: [24, 24],
      iconAnchor: [12, 12],
    });
    L.marker(pt, { icon: skipIcon })
      .addTo(map)
      .bindPopup(
        `<div class="text-xs leading-relaxed">
          <div class="font-bold text-slate-700">${sk.name} (Skipped)</div>
          <div class="text-rose-600 font-semibold">${sk.tag}</div>
          <div class="text-slate-600">${sk.reason}</div>
        </div>`
      );
  });

  if (routeCoords.length > 0) {
    map.fitBounds(routeCoords, { padding: [45, 45], maxZoom: 15 });
  } else if (boundsPts.length > 0) {
    map.fitBounds(boundsPts, { padding: [45, 45], maxZoom: 14 });
  } else {
    map.setView([12.9716, 77.5946], 13);
  }

  window.mapFitRoute = () => {
    const pts = routeCoords.length > 0 ? routeCoords : boundsPts;
    if (pts.length > 0) map.fitBounds(pts, { padding: [45, 45], maxZoom: 15 });
  };
  window.mapFitAll = () => {
    if (boundsPts.length > 0) map.fitBounds(boundsPts, { padding: [45, 45], maxZoom: 14 });
  };

  return map;
};

window.renderNodeGraphSVG = function (containerId, result) {
  const container = document.getElementById(containerId);
  if (!container || !result) return;

  const c = result.constraints || {};
  const stops = result.itinerary || [];
  const skipped = result.skipped || [];

  const chainNodes = [
    { label: c.start_hub || "Start Hub", sub: `Depart ${c.start_time}`, kind: "hub" },
    ...stops.map((s) => ({
      label: `#${s.order} ${s.name}`,
      sub: `${s.visit_start}–${s.visit_end} (${s.visit_duration_mins}m)`,
      edge: `${s.travel_mins}m`,
      kind: "visit",
    })),
  ];

  // Layout nodes in clean rows of up to 3 nodes so cards stay large & legible
  const cols = 3;
  const nodeW = 210;
  const nodeH = 74;
  const gapX = 64;
  const gapY = 58;
  const startX = 24;
  const startY = 28;

  const chainRows = Math.ceil(chainNodes.length / cols);
  const totalW = Math.max(780, startX * 2 + Math.min(cols, chainNodes.length) * nodeW + (Math.min(cols, chainNodes.length) - 1) * gapX);
  const skippedStartY = startY + chainRows * (nodeH + gapY) + 18;
  const skippedRows = Math.ceil(skipped.length / cols);
  const totalH = skipped.length > 0 ? skippedStartY + 24 + skippedRows * (64 + 18) : skippedStartY + 12;

  let svg = `<svg width="${totalW}" height="${totalH}" viewBox="0 0 ${totalW} ${totalH}" class="select-none">`;
  svg += `<defs>
    <marker id="arrow-indigo" markerWidth="9" markerHeight="9" refX="7" refY="3.5" orient="auto">
      <path d="M0,0 L7,3.5 L0,7 Z" fill="#4f46e5" />
    </marker>
  </defs>`;

  const posOf = (idx) => {
    const row = Math.floor(idx / cols);
    const col = idx % cols;
    return {
      x: startX + col * (nodeW + gapX),
      y: startY + row * (nodeH + gapY),
      row,
      col,
    };
  };

  // Draw edges first
  chainNodes.forEach((n, idx) => {
    if (idx === 0) return;
    const prev = posOf(idx - 1);
    const curr = posOf(idx);
    if (prev.row === curr.row) {
      const x1 = prev.x + nodeW;
      const y1 = prev.y + nodeH / 2;
      const x2 = curr.x - 6;
      const midX = (x1 + curr.x) / 2;
      svg += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y1}" stroke="#4f46e5" stroke-width="2.4" marker-end="url(#arrow-indigo)" />`;
      svg += `<rect x="${midX - 20}" y="${y1 - 22}" width="40" height="18" rx="9" fill="#eef2ff" stroke="#a5b4fc" />`;
      svg += `<text x="${midX}" y="${y1 - 9}" text-anchor="middle" font-size="11" font-family="JetBrains Mono" fill="#4338ca" font-weight="700">${n.edge}</text>`;
    } else {
      // Connector from end of previous row down to start of next row
      const x1 = prev.x + nodeW / 2;
      const y1 = prev.y + nodeH;
      const x2 = curr.x + nodeW / 2;
      const y2 = curr.y - 6;
      const midY = (y1 + curr.y) / 2;
      svg += `<path d="M ${x1} ${y1} L ${x1} ${midY} L ${x2} ${midY} L ${x2} ${y2}" fill="none" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arrow-indigo)" />`;
      svg += `<rect x="${(x1 + x2) / 2 - 20}" y="${midY - 9}" width="40" height="18" rx="9" fill="#eef2ff" stroke="#a5b4fc" />`;
      svg += `<text x="${(x1 + x2) / 2}" y="${midY + 4}" text-anchor="middle" font-size="11" font-family="JetBrains Mono" fill="#4338ca" font-weight="700">${n.edge}</text>`;
    }
  });

  // Draw visited & hub nodes
  chainNodes.forEach((n, idx) => {
    const { x, y } = posOf(idx);
    const fill = n.kind === "hub" ? "#0d9488" : "#4f46e5";
    const bg = n.kind === "hub" ? "#f0fdfa" : "#eef2ff";
    const stroke = n.kind === "hub" ? "#5eead4" : "#a5b4fc";
    svg += `<rect x="${x}" y="${y}" width="${nodeW}" height="${nodeH}" rx="14" fill="${bg}" stroke="${stroke}" stroke-width="1.8" />`;
    svg += `<circle cx="${x + 18}" cy="${y + 25}" r="6" fill="${fill}" />`;
    const shortTitle = n.label.length > 21 ? n.label.slice(0, 20) + "…" : n.label;
    svg += `<text x="${x + 32}" y="${y + 29}" font-size="13" font-weight="700" fill="#0f172a">${shortTitle}</text>`;
    svg += `<text x="${x + 16}" y="${y + 53}" font-size="11.5" font-family="JetBrains Mono" fill="#475569">${n.sub}</text>`;
  });

  // Skipped Nodes below
  if (skipped.length > 0) {
    svg += `<text x="${startX}" y="${skippedStartY}" font-size="12" font-weight="700" fill="#64748b">SKIPPED NODES (${skipped.length})</text>`;
    skipped.forEach((sk, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      const x = startX + col * (nodeW + 24);
      const y = skippedStartY + 14 + row * 78;
      const shortName = sk.name.length > 22 ? sk.name.slice(0, 21) + "…" : sk.name;
      svg += `<rect x="${x}" y="${y}" width="${nodeW}" height="62" rx="12" fill="#f1f5f9" stroke="#cbd5e1" stroke-dasharray="5 3" stroke-width="1.5" />`;
      svg += `<text x="${x + 14}" y="${y + 25}" font-size="12.5" font-weight="600" fill="#475569">${shortName}</text>`;
      svg += `<text x="${x + 14}" y="${y + 46}" font-size="10.5" font-family="JetBrains Mono" fill="#e11d48">${sk.tag} (${sk.category || 'skip'})</text>`;
    });
  }

  svg += `</svg>`;
  container.innerHTML = svg;

  // Interactive Zoom & Pan inside #graph-viewport
  const viewport = document.getElementById("graph-viewport");
  const zoomLabel = document.getElementById("graph-zoom-label");
  if (!viewport) return;

  let scale = 1;
  let panX = 0;
  let panY = 0;
  let dragging = false;
  let dragStartX = 0;
  let dragStartY = 0;

  const applyTransform = () => {
    container.style.transform = `translate(${panX}px, ${panY}px) scale(${scale})`;
    if (zoomLabel) zoomLabel.textContent = `${Math.round(scale * 100)}%`;
  };

  window.graphZoom = (delta) => {
    scale = Math.min(2.4, Math.max(0.45, +(scale + delta).toFixed(2)));
    applyTransform();
  };
  window.graphReset = () => {
    scale = 1;
    panX = 0;
    panY = 0;
    applyTransform();
  };

  viewport.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const step = e.deltaY < 0 ? 0.12 : -0.12;
      window.graphZoom(step);
    },
    { passive: false }
  );

  viewport.addEventListener("mousedown", (e) => {
    dragging = true;
    dragStartX = e.clientX - panX;
    dragStartY = e.clientY - panY;
  });
  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    panX = e.clientX - dragStartX;
    panY = e.clientY - dragStartY;
    applyTransform();
  });
  window.addEventListener("mouseup", () => {
    dragging = false;
  });

  applyTransform();
};
