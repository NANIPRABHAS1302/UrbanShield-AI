const API_BASE = window.location.protocol === "file:" ? "http://127.0.0.1:8000/api" : "/api";
const appState = {
  zones: [],
  fullZones: [],
  indiaRegions: [],
  indiaPlaces: [],
  selectedStateIso: null,
  selectedPlaceSlug: null,
  // Transient in-memory GPS state only — never persisted to localStorage,
  // and never sent to the backend except when the user explicitly runs an analysis or SOS.
  sessionLocation: null,
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function getCssVar(name, fallback = "") {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371;
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function findNearestZone(lat, lng) {
  let best = null;
  let minDist = Infinity;
  for (const zone of appState.fullZones || []) {
    if (typeof zone.lat !== "number" || typeof zone.lng !== "number") continue;
    const dist = haversineKm(lat, lng, zone.lat, zone.lng);
    if (dist < minDist) {
      minDist = dist;
      best = { ...zone, distance_km: dist };
    }
  }
  return best;
}

// =========================================================================
// Centralized Leaflet Tile & Theme Sync Registry (ALL Maps)
// =========================================================================
function getTileSpec(theme) {
  if (theme === "dark") {
    return {
      url: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions" target="_blank" rel="noopener">CARTO</a>',
    };
  }
  return {
    url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
  };
}

const mapRegistry = new Map();

const UrbanShieldMaps = {
  createTileLayer(theme) {
    const activeTheme = theme || document.documentElement.getAttribute("data-theme") || "dark";
    const spec = getTileSpec(activeTheme);
    return L.tileLayer(spec.url, { maxZoom: 19, attribution: spec.attribution });
  },
  register(id, map, tileLayer) {
    mapRegistry.set(id, { map, tileLayer });
  },
  unregister(id) {
    mapRegistry.delete(id);
  },
  syncTiles(theme) {
    if (typeof L === "undefined") return;
    mapRegistry.forEach((entry, id) => {
      if (!entry || !entry.map) return;
      if (entry.tileLayer && entry.map.hasLayer(entry.tileLayer)) {
        entry.map.removeLayer(entry.tileLayer);
      }
      const nextLayer = this.createTileLayer(theme);
      nextLayer.addTo(entry.map);
      if (typeof nextLayer.bringToBack === "function") {
        nextLayer.bringToBack();
      }
      mapRegistry.set(id, { map: entry.map, tileLayer: nextLayer });
    });
  },
};
window.UrbanShieldMaps = UrbanShieldMaps;

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || "UrbanShield API request failed");
  }
  return data;
}

function riskClass(level = "") {
  const clean = level.toLowerCase();
  if (clean === "low") return "risk-low";
  if (clean === "moderate") return "risk-moderate";
  if (clean === "critical") return "risk-critical";
  return "risk-high";
}

function riskColorForLevel(level = "") {
  const clean = level.toLowerCase();
  if (clean === "low") return getCssVar("--green", "#047857");
  if (clean === "moderate") return getCssVar("--amber", "#b45309");
  if (clean === "critical") return getCssVar("--red-strong", "#991b1b");
  return getCssVar("--red", "#b91c1c");
}

function riskBadge(risk) {
  return `<span class="risk-badge ${riskClass(risk.level)}">${escapeHtml(risk.label || risk.level)} ${Math.round((risk.score || 0) * 100)}%</span>`;
}

function scoreBar(score) {
  const pct = Math.round((score || 0) * 100);
  const tone = pct >= 75 ? "critical" : pct >= 50 ? "watch" : "";
  return `<div class="bar"><div class="bar-fill ${tone}" style="width:${pct}%"></div></div>`;
}

function setHtml(id, html) {
  const node = document.getElementById(id);
  if (node) node.innerHTML = html;
}

// =========================================================================
// Theme Management (prefers-color-scheme default + localStorage + all maps)
// =========================================================================
function resolvePreferredTheme() {
  try {
    const saved = localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch (_) {}
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function applyTheme(theme, persist = false) {
  document.documentElement.setAttribute("data-theme", theme);
  if (persist) {
    try {
      localStorage.setItem("theme", theme);
    } catch (_) {}
  }
  updateThemeIcon(theme);
  UrbanShieldMaps.syncTiles(theme);
}

function initTheme() {
  const toggle = $("#themeToggle");
  const initialTheme = resolvePreferredTheme();
  applyTheme(initialTheme, false);

  if (toggle) {
    toggle.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "dark";
      const next = current === "dark" ? "light" : "dark";
      applyTheme(next, true);
    });
  }

  if (window.matchMedia) {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const handleOsChange = (event) => {
      let hasSaved = false;
      try {
        hasSaved = Boolean(localStorage.getItem("theme"));
      } catch (_) {}
      if (!hasSaved) {
        applyTheme(event.matches ? "dark" : "light", false);
      }
    };
    if (typeof media.addEventListener === "function") {
      media.addEventListener("change", handleOsChange);
    }
  }
}

function updateThemeIcon(theme) {
  const icon = $("#themeIcon");
  const toggle = $("#themeToggle");
  if (toggle) {
    toggle.setAttribute(
      "aria-label",
      theme === "dark" ? "Switch to light theme" : "Switch to dark theme"
    );
    toggle.setAttribute(
      "title",
      theme === "dark" ? "Switch to light theme" : "Switch to dark theme"
    );
  }
  if (!icon) return;
  if (theme === "light") {
    icon.innerHTML = `<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>`;
  } else {
    icon.innerHTML = `<circle cx="12" cy="12" r="5"/><path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/>`;
  }
}

// =========================================================================
// Live Device Clock + Timezone + Default Departure Time
// =========================================================================
function formatLocalDatetimeInput(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

function toTimezoneOffsetIso(localValue) {
  if (!localValue) return undefined;
  const parsed = new Date(localValue);
  if (Number.isNaN(parsed.getTime())) return localValue;
  const offsetMin = -parsed.getTimezoneOffset();
  const sign = offsetMin >= 0 ? "+" : "-";
  const absMin = Math.abs(offsetMin);
  const pad = (n) => String(n).padStart(2, "0");
  const hh = pad(Math.floor(absMin / 60));
  const mm = pad(absMin % 60);
  const base = localValue.length === 16 ? `${localValue}:00` : localValue;
  return `${base}${sign}${hh}:${mm}`;
}

function initClock() {
  const sysTimeSpan = $("#sysTime span");
  if (!sysTimeSpan) return;

  const formatter = new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
    timeZoneName: "short",
  });

  const updateClock = () => {
    sysTimeSpan.textContent = formatter.format(new Date());
  };

  updateClock();
  setInterval(updateClock, 1000);
}

function initDepartureTimeInputs() {
  const nowStr = formatLocalDatetimeInput(new Date());
  $$('input[name="departure_time"]').forEach((input) => {
    if (!input.value) {
      input.value = nowStr;
    }
  });
}

// =========================================================================
// Privacy-First Live Location ("Use my location" on explicit user action)
// =========================================================================
function initHeaderLocationBadge() {
  const sysLocationSpan = $("#sysLocation span");
  if (sysLocationSpan) {
    sysLocationSpan.textContent = "Manual / Select zone";
  }
}

function requestUserLocation({ onSuccess, onError }) {
  if (!navigator.geolocation) {
    onError("Geolocation is not supported by this browser.");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const loc = {
        lat: pos.coords.latitude,
        lng: pos.coords.longitude,
        accuracy: Math.round(pos.coords.accuracy || 0),
      };
      // Transient memory only — never written to localStorage
      appState.sessionLocation = loc;
      const sysLocationSpan = $("#sysLocation span");
      if (sysLocationSpan) {
        sysLocationSpan.textContent = `${loc.lat.toFixed(4)}, ${loc.lng.toFixed(4)} (±${loc.accuracy}m)`;
      }
      onSuccess(loc);
    },
    (err) => {
      let reason = "Location unavailable";
      if (err && err.code === 1) reason = "Location permission denied";
      else if (err && err.code === 2) reason = "GPS position unavailable";
      else if (err && err.code === 3) reason = "Location request timed out";
      onError(reason);
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
  );
}

function bindLocationButtons() {
  $$("[data-use-location]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const form = btn.closest("form");
      const statusSelector = btn.dataset.locationStatus;
      const statusEl = statusSelector ? $(statusSelector) : null;
      const targetSelectName = btn.dataset.locationTarget || "start_zone";
      const mapId = form ? form.dataset.mapTarget : null;

      btn.disabled = true;
      if (statusEl) {
        statusEl.innerHTML = `<span>Requesting device GPS…</span>`;
      }

      requestUserLocation({
        onSuccess: (loc) => {
          btn.disabled = false;
          const nearest = findNearestZone(loc.lat, loc.lng);
          if (form && nearest) {
            const select = form.querySelector(`select[name="${targetSelectName}"]`);
            if (select) select.value = nearest.id;
            const latInput = form.querySelector('input[name="lat"]');
            const lngInput = form.querySelector('input[name="lng"]');
            if (latInput) latInput.value = loc.lat.toFixed(6);
            if (lngInput) lngInput.value = loc.lng.toFixed(6);
          }

          if (statusEl) {
            const zoneText = nearest
              ? `Nearest zone: <strong>${escapeHtml(nearest.name)}</strong> (${nearest.distance_km.toFixed(1)} km)`
              : `${loc.lat.toFixed(4)}, ${loc.lng.toFixed(4)}`;
            statusEl.innerHTML = `${zoneText} <span class="accuracy-pill">Accuracy ±${loc.accuracy}m</span>`;
          }

          if (mapId && routeMapInstances[mapId]) {
            updateRouteMapUserLocation(mapId, loc);
          }
        },
        onError: (reason) => {
          btn.disabled = false;
          if (statusEl) {
            statusEl.innerHTML = `<span class="location-fallback-note">${escapeHtml(reason)} — use the zone dropdown or click a zone on the map.</span>`;
          }
        },
      });
    });
  });
}

// =========================================================================
// Zones & Route Analysis + Interactive Leaflet Route Maps
// =========================================================================
async function loadZones() {
  const data = await api("/zones");
  appState.zones = data.options || [];
  appState.fullZones = data.zones || [];
  $$("select[data-zone-select]").forEach((select) => {
    const selected = select.dataset.default || select.value;
    select.innerHTML = appState.zones
      .map((zone) => `<option value="${escapeHtml(zone.id)}">${escapeHtml(zone.name)}</option>`)
      .join("");
    if (selected) select.value = selected;
  });
}

function routePayload(form) {
  const formData = new FormData(form);
  const payload = Object.fromEntries(formData.entries());
  payload.women_mode = Boolean($('[name="women_mode"]', form)?.checked);
  if (payload.departure_time) {
    payload.departure_time = toTimezoneOffsetIso(payload.departure_time);
  } else {
    delete payload.departure_time;
  }
  // Only include GPS coordinates when running an explicit route analysis and user opted in
  if (appState.sessionLocation) {
    payload.user_lat = appState.sessionLocation.lat;
    payload.user_lng = appState.sessionLocation.lng;
  }
  return payload;
}

const routeMapInstances = {};

function initRouteMap(mapId, form) {
  const container = document.getElementById(mapId);
  if (!container || typeof L === "undefined") return;
  if (routeMapInstances[mapId]) return;

  const map = L.map(mapId).setView([12.9716, 77.615], 12);
  const tileLayer = UrbanShieldMaps.createTileLayer();
  tileLayer.addTo(map);
  UrbanShieldMaps.register(mapId, map, tileLayer);

  const zoneLayer = L.layerGroup().addTo(map);
  const routeLayer = L.layerGroup().addTo(map);
  const userLayer = L.layerGroup().addTo(map);

  // Plot all city zones with map-click fallback to pick Start / Destination
  (appState.fullZones || []).forEach((zone) => {
    const crime = zone.crime_index ?? 0.35;
    const tone =
      crime >= 0.6
        ? getCssVar("--red", "#b91c1c")
        : crime >= 0.4
          ? getCssVar("--amber", "#b45309")
          : getCssVar("--green", "#047857");

    const marker = L.circleMarker([zone.lat, zone.lng], {
      radius: 7,
      color: tone,
      fillColor: tone,
      fillOpacity: 0.75,
      weight: 2,
    }).addTo(zoneLayer);

    marker.bindPopup(`
      <div style="font-family:'Inter',sans-serif;">
        <strong>${escapeHtml(zone.name)}</strong><br/>
        <span style="font-size:0.8rem;opacity:0.8;">${escapeHtml(zone.category || "")}</span><br/>
        <div style="display:flex;gap:6px;margin-top:8px;">
          <button type="button" class="compact secondary" data-pick-zone="${escapeHtml(zone.id)}" data-pick-role="start_zone">Set Start</button>
          <button type="button" class="compact secondary" data-pick-zone="${escapeHtml(zone.id)}" data-pick-role="end_zone">Set End</button>
        </div>
      </div>
    `);
  });

  map.on("popupopen", (event) => {
    const popupEl = event.popup.getElement();
    if (!popupEl || !form) return;
    $$("[data-pick-zone]", popupEl).forEach((btn) => {
      btn.addEventListener("click", () => {
        const zoneId = btn.dataset.pickZone;
        const role = btn.dataset.pickRole;
        const select = form.querySelector(`select[name="${role}"]`);
        if (select) {
          select.value = zoneId;
        }
        map.closePopup();
        const startVal = form.querySelector('select[name="start_zone"]')?.value;
        const endVal = form.querySelector('select[name="end_zone"]')?.value;
        if (startVal && endVal && startVal !== endVal) {
          form.requestSubmit();
        }
      });
    });
  });

  routeMapInstances[mapId] = { map, zoneLayer, routeLayer, userLayer };
}

function updateRouteMapUserLocation(mapId, loc) {
  const ctx = routeMapInstances[mapId];
  if (!ctx || typeof L === "undefined") return;
  ctx.userLayer.clearLayers();
  const blue = getCssVar("--blue", "#1d4ed8");
  L.circle([loc.lat, loc.lng], {
    radius: Math.max(loc.accuracy || 50, 30),
    color: blue,
    fillColor: blue,
    fillOpacity: 0.14,
    weight: 2,
  })
    .addTo(ctx.userLayer)
    .bindTooltip(`Your location accuracy: ±${loc.accuracy}m`);

  L.circleMarker([loc.lat, loc.lng], {
    radius: 6,
    color: "#ffffff",
    fillColor: blue,
    fillOpacity: 1,
    weight: 2,
  })
    .addTo(ctx.userLayer)
    .bindPopup(`<strong>Your Location</strong><br/>Accuracy: ±${loc.accuracy}m`);

  ctx.map.setView([loc.lat, loc.lng], 13);
}

function renderRouteOnMap(mapId, data) {
  const ctx = routeMapInstances[mapId];
  if (!ctx || typeof L === "undefined") return;

  ctx.routeLayer.clearLayers();
  const recommended = data.recommended_route;
  const alternatives = data.alternatives || [];
  const zoneById = Object.fromEntries((appState.fullZones || []).map((z) => [z.id, z]));

  const routeLatLngs = (routeObj) => {
    if (Array.isArray(routeObj.coordinates) && routeObj.coordinates.length) {
      return routeObj.coordinates.map((c) => [c.lat, c.lng]);
    }
    return (routeObj.zone_ids || [])
      .map((id) => zoneById[id])
      .filter(Boolean)
      .map((z) => [z.lat, z.lng]);
  };

  // Draw alternative routes first as dashed muted lines
  alternatives.slice(1).forEach((alt) => {
    const pts = routeLatLngs(alt);
    if (pts.length < 2) return;
    L.polyline(pts, {
      color: getCssVar("--muted", "#64748b"),
      weight: 4,
      opacity: 0.7,
      dashArray: "8, 8",
    })
      .addTo(ctx.routeLayer)
      .bindPopup(
        `<strong>Alternative (${escapeHtml(alt.preference)})</strong><br/>Risk: ${escapeHtml(
          alt.risk.label
        )} (${Math.round(alt.risk.score * 100)}%)<br/>${alt.distance_km} km • ${alt.travel_time_min} min`
      );
  });

  // Draw recommended route as solid high-contrast polyline
  const recPts = routeLatLngs(recommended);
  if (recPts.length >= 2) {
    const recColor = riskColorForLevel(recommended.risk.level);
    const poly = L.polyline(recPts, {
      color: recColor,
      weight: 6,
      opacity: 0.92,
    })
      .addTo(ctx.routeLayer)
      .bindPopup(
        `<strong>Recommended (${escapeHtml(recommended.preference)})</strong><br/>Risk: ${escapeHtml(
          recommended.risk.label
        )} (${Math.round(recommended.risk.score * 100)}%)<br/>${recommended.distance_km} km • ${
          recommended.travel_time_min
        } min`
      );

    // Highlight start & destination pins + emergency coverage rings along path
    recommended.zone_ids.forEach((zoneId, idx) => {
      const z = zoneById[zoneId];
      if (!z) return;
      if ((z.help_points || 0) > 0) {
        L.circle([z.lat, z.lng], {
          radius: 550,
          color: getCssVar("--blue", "#1d4ed8"),
          fillColor: getCssVar("--blue", "#1d4ed8"),
          fillOpacity: 0.06,
          weight: 1.5,
          dashArray: "4, 5",
        }).addTo(ctx.routeLayer);
      }
      if (idx === 0 || idx === recommended.zone_ids.length - 1) {
        const tag = idx === 0 ? "Start" : "Destination";
        L.marker([z.lat, z.lng])
          .addTo(ctx.routeLayer)
          .bindPopup(`<strong>${tag}: ${escapeHtml(z.name)}</strong><br/>Help points: ${z.help_points || 0}`);
      }
    });

    ctx.map.fitBounds(poly.getBounds(), { padding: [36, 36] });
  }
}

function renderRouteResult(data, targetId) {
  const route = data.recommended_route;
  const signals = route.risk.signals || {};
  const alternatives = data.alternatives || [];
  setHtml(
    targetId,
    `<div class="list-item" style="border-left: 4px solid ${riskColorForLevel(route.risk.level)}">
      <div class="list-title">
        <span>${escapeHtml(data.query.start_name)} to ${escapeHtml(data.query.end_name)}</span>
        ${riskBadge(route.risk)}
      </div>
      <div class="route-path">
        ${route.zone_names.map((name) => `<span class="route-node">${escapeHtml(name)}</span>`).join(" &rarr; ")}
      </div>
      <div class="list-meta">${route.distance_km} km &bull; ${route.travel_time_min} mins &bull; ${escapeHtml(data.time_context.label)} (${String(data.time_context.hour).padStart(2, "0")}:00)</div>
      <div class="signal-grid">
        ${Object.entries(signals)
          .map(
            ([name, score]) =>
              `<div class="signal"><span>${escapeHtml(name.replace("_", " "))}</span><strong>${Math.round(score * 100)}%</strong>${scoreBar(score)}</div>`
          )
          .join("")}
      </div>
      <div class="list-meta"><strong>Engine Recommendation:</strong> ${route.recommendations.map(escapeHtml).join(" ")}</div>
    </div>
    <div class="list" style="margin-top:16px">
      <h3>Alternative Route Calculations</h3>
      ${alternatives
        .map(
          (item) => `<div class="list-item" style="border-left:4px solid ${riskColorForLevel(item.risk.level)}">
            <div class="list-title"><span>${escapeHtml(item.preference)} path</span>${riskBadge(item.risk)}</div>
            <div class="list-meta">${item.zone_names.map(escapeHtml).join(" &rarr; ")} &bull; ${item.travel_time_min} mins &bull; ${item.distance_km} km</div>
          </div>`
        )
        .join("")}
    </div>`
  );
}

function bindRouteForms() {
  $$("form[data-route-form]").forEach((form) => {
    const mapId = form.dataset.mapTarget;
    if (mapId) {
      initRouteMap(mapId, form);
    }
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const targetId = form.dataset.resultTarget || "routeResult";
      setHtml(targetId, `<p class="empty">Evaluating route risks...</p>`);
      try {
        const data = await api("/analyze-route", {
          method: "POST",
          body: JSON.stringify(routePayload(form)),
        });
        renderRouteResult(data, targetId);
        if (mapId) {
          renderRouteOnMap(mapId, data);
        }
      } catch (error) {
        setHtml(targetId, `<p class="empty">${escapeHtml(error.message)}</p>`);
      }
    });
  });
}

// =========================================================================
// Dashboard Safety Map (#safetyMap)
// =========================================================================
let mapInstance = null;

async function renderMap(heatmapData) {
  const mapContainer = $("#safetyMap");
  if (!mapContainer || typeof L === "undefined") return;

  if (mapInstance) {
    UrbanShieldMaps.unregister("safetyMap");
    mapInstance.remove();
    mapInstance = null;
  }

  mapInstance = L.map("safetyMap").setView([12.9762, 77.615], 12);
  const tileLayer = UrbanShieldMaps.createTileLayer();
  tileLayer.addTo(mapInstance);
  UrbanShieldMaps.register("safetyMap", mapInstance, tileLayer);

  let routesData = { edges: [] };
  try {
    routesData = await api("/routes");
  } catch (err) {
    console.error("Failed to load routes for map", err);
  }

  const zoneCoords = {};
  heatmapData.forEach((z) => {
    zoneCoords[z.zone_id] = [z.lat, z.lng];
  });

  const red = getCssVar("--red", "#b91c1c");
  const amber = getCssVar("--amber", "#b45309");
  const green = getCssVar("--green", "#047857");
  const blue = getCssVar("--blue", "#1d4ed8");

  // Render transit connectors colored & dashed by congestion band
  routesData.edges.forEach((edge) => {
    const startCoords = zoneCoords[edge.from];
    const endCoords = zoneCoords[edge.to];
    if (startCoords && endCoords) {
      const congestion = edge.congestion || 0.5;
      const pathColor = congestion >= 0.7 ? red : congestion >= 0.45 ? amber : green;
      const weight = congestion >= 0.7 ? 5 : 3;

      L.polyline([startCoords, endCoords], {
        color: pathColor,
        weight,
        opacity: 0.72,
        dashArray: congestion >= 0.7 ? null : "5, 6",
      })
        .addTo(mapInstance)
        .bindPopup(`
          <div style="font-family:'Inter',sans-serif;">
            <strong style="font-size:0.95rem;">Transit Channel Connection</strong><br/>
            From: <strong>${escapeHtml(edge.from.replaceAll("_", " ").toUpperCase())}</strong><br/>
            To: <strong>${escapeHtml(edge.to.replaceAll("_", " ").toUpperCase())}</strong><br/><br/>
            Congestion Level: <strong>${Math.round(congestion * 100)}%</strong><br/>
            Base Route Safety: <strong>${Math.round(edge.base_safety * 100)}%</strong><br/>
            Transit Duration: <strong>${edge.travel_time_min} mins</strong>
          </div>
        `);
    }
  });

  // Render zone risk rings + emergency coverage rings + markers
  heatmapData.forEach((zone) => {
    const risk = zone.risk_score;
    const color = risk >= 0.75 ? red : risk >= 0.5 ? amber : green;
    const bandLabel = risk >= 0.75 ? "CRITICAL" : risk >= 0.5 ? "HIGH / WATCH" : "LOW / STABLE";

    L.circle([zone.lat, zone.lng], {
      color,
      fillColor: color,
      fillOpacity: 0.22,
      radius: 450,
    }).addTo(mapInstance);

    const zoneMeta = (appState.fullZones || []).find((z) => z.id === zone.zone_id) || {};
    const helpPoints = zoneMeta.help_points || 0;

    if (helpPoints > 0) {
      L.circle([zone.lat, zone.lng], {
        color: blue,
        fillColor: blue,
        fillOpacity: 0.05,
        radius: 750,
        weight: 1.5,
        dashArray: "4, 5",
      }).addTo(mapInstance);
    }

    L.marker([zone.lat, zone.lng])
      .addTo(mapInstance)
      .bindPopup(`
        <div style="font-family:'Inter',sans-serif;">
          <strong style="font-size:1rem;display:block;margin-bottom:2px;">${escapeHtml(zone.zone_name)}</strong>
          <span style="font-size:0.8rem;opacity:0.8;display:block;margin-bottom:8px;">${escapeHtml(zone.category)}</span>
          Risk Score: <strong>${Math.round(risk * 100)}% (${bandLabel})</strong><br/>
          CCTV Coverage: <strong>${Math.round((zone.signals.cctv_coverage || 0.5) * 100)}%</strong><br/>
          Help Points Available: <strong>${helpPoints} units</strong><br/>
          Police ETA: <strong>${zoneMeta.police_eta_min || 10} mins</strong>
        </div>
      `);
  });
}

function renderIncidentsList(incidents) {
  setHtml(
    "incidentList",
    (incidents || []).length
      ? incidents
          .map(
            (incident) => `<div class="list-item border-amber">
              <div class="list-title"><span>${escapeHtml(incident.incident_type.replaceAll("_", " "))}</span><span class="risk-badge ${riskClass(incident.severity === "medium" ? "moderate" : incident.severity)}">${escapeHtml(incident.severity.toUpperCase())}</span></div>
              <div class="list-meta">Zone: ${escapeHtml(incident.zone_name || incident.zone_id)} &bull; Status: ${escapeHtml(incident.status.toUpperCase())}</div>
              <p style="margin-top:8px;font-size:0.88rem;color:var(--muted);">${escapeHtml(incident.description)}</p>
            </div>`
          )
          .join("")
      : `<p class="empty">No citizen incidents reported yet.</p>`
  );
}

function renderDashboard(data) {
  setHtml(
    "dashboardStats",
    `<div class="metric-card"><div class="metric-label">Active Monitoring Zones</div><div class="metric-value">${data.zones_count}</div></div>
    <div class="metric-card"><div class="metric-label">High Risk Hotspots</div><div class="metric-value">${data.high_risk_zones.length}</div></div>
    <div class="metric-card"><div class="metric-label">SOS Dispatches Recorded</div><div class="metric-value">${data.recent_sos_events.length}</div></div>`
  );

  setHtml(
    "heatmapList",
    (data.heatmap || [])
      .map(
        (zone) => `<div class="list-item ${zone.risk_score >= 0.75 ? "border-red" : zone.risk_score >= 0.5 ? "border-amber" : "border-green"}">
          <div class="list-title"><span>${escapeHtml(zone.zone_name)}</span><span>${Math.round(zone.risk_score * 100)}%</span></div>
          ${scoreBar(zone.risk_score)}
          <div class="list-meta">${escapeHtml(zone.category)} &bull; ${escapeHtml(zone.status.toUpperCase())}</div>
        </div>`
      )
      .join("")
  );

  setHtml(
    "dangerList",
    (data.danger_zones || []).length
      ? (data.danger_zones || [])
          .map(
            (zone) => `<div class="list-item border-red">
              <div class="list-title"><span>${escapeHtml(zone.zone_name)}</span><span class="risk-badge risk-critical">${zone.active_now ? "Active Window" : "Monitored"}</span></div>
              ${scoreBar(zone.effective_risk)}
              <div class="list-meta"><strong>Guidelines:</strong> ${escapeHtml(zone.recommendation)}</div>
            </div>`
          )
          .join("")
      : `<p class="empty">No active danger zone alerts.</p>`
  );

  renderIncidentsList(data.recent_incidents);
  setHtml("pipelineList", (data.model_pipeline || []).map((step) => `<span>${escapeHtml(step)}</span>`).join(""));

  if ($("#safetyMap")) {
    renderMap(data.heatmap);
  }
}

async function loadDashboard() {
  if (!$("#dashboardStats") && !$("#heatmapList") && !$("#dangerList")) return;
  try {
    renderDashboard(await api("/dashboard"));
  } catch (error) {
    setHtml("dashboardStats", `<p class="empty">${escapeHtml(error.message)}</p>`);
  }
}

// Dedicated incident loader (fixes incidents.html hanging on "Loading...")
async function loadIncidents() {
  if (!$("#incidentList")) return;
  try {
    const data = await api("/incidents");
    renderIncidentsList(data.incidents || []);
  } catch (error) {
    setHtml("incidentList", `<p class="empty">${escapeHtml(error.message)}</p>`);
  }
}

function bindIncidentForm() {
  const form = $("#incidentForm");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    setHtml("incidentResult", `<p class="empty">Submitting incident...</p>`);
    try {
      const payload = Object.fromEntries(new FormData(form).entries());
      const data = await api("/incidents", { method: "POST", body: JSON.stringify(payload) });
      setHtml(
        "incidentResult",
        `<div class="list-item border-green">Community Incident Logged Successfully. Ticket ID: ${escapeHtml(data.incident.id)}</div>`
      );
      form.reset();
      await loadIncidents();
      await loadDashboard();
    } catch (error) {
      setHtml("incidentResult", `<p class="empty">${escapeHtml(error.message)}</p>`);
    }
  });
}

// =========================================================================
// SOS Page
// =========================================================================
async function loadSosContacts() {
  const container = $("#sosContactsList");
  if (!container) return;
  try {
    const [guardianData, personalData] = await Promise.all([api("/guardian"), api("/guardians")]);
    const emergency = guardianData.emergency_contacts || [];
    const personal = (personalData.guardians || []).map((g) => ({
      name: g.name,
      type: `guardian (${g.relationship})`,
      phone: g.phone,
    }));
    const combined = [...emergency, ...personal];
    if (!combined.length) {
      container.innerHTML = `<p class="empty">No contacts configured yet.</p>`;
      return;
    }
    container.innerHTML = combined
      .map(
        (c) => `<div class="list-item border-accent">
          <div class="list-title"><span>${escapeHtml(c.name)}</span><span class="risk-badge risk-low">${escapeHtml(String(c.type || "contact").toUpperCase())}</span></div>
          <div class="list-meta">Phone: ${escapeHtml(c.phone)}</div>
        </div>`
      )
      .join("");
  } catch (err) {
    container.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

async function loadSosEvents() {
  if (!$("#sosEvents")) return;
  const data = await api("/sos");
  setHtml(
    "sosEvents",
    (data.events || []).length
      ? data.events
          .map(
            (event) => `<div class="list-item border-red">
              <div class="list-title"><span>${escapeHtml(event.user_name)} (${escapeHtml(event.category || "emergency")})</span><span class="risk-badge ${riskClass(event.risk_level)}">${escapeHtml(event.risk_level)}</span></div>
              <div class="list-meta">Zone: ${escapeHtml(event.zone_name)} &bull; Notified: ${(event.notified_contacts || []).length} contact(s)</div>
              <p style="margin-top:8px;font-size:0.85rem;color:var(--muted);">${escapeHtml(event.message)}</p>
            </div>`
          )
          .join("")
      : `<p class="empty">No simulated SOS dispatches recorded.</p>`
  );
}

function bindSosForm() {
  const form = $("#sosForm");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    setHtml("sosResult", `<p class="empty">Initiating emergency transmission...</p>`);
    try {
      const payload = Object.fromEntries(new FormData(form).entries());
      payload.women_mode = Boolean($('[name="women_mode"]', form)?.checked);
      if (payload.lat === "") delete payload.lat;
      else if (payload.lat !== undefined) payload.lat = Number(payload.lat);
      if (payload.lng === "") delete payload.lng;
      else if (payload.lng !== undefined) payload.lng = Number(payload.lng);

      const data = await api("/sos", { method: "POST", body: JSON.stringify(payload) });
      const eventData = data.sos_event;
      setHtml(
        "sosResult",
        `<div class="list-item border-red" style="margin-top:16px;">
          <div class="list-title"><span>SOS Active &bull; ${escapeHtml(eventData.id)}</span><span class="risk-badge risk-critical">Dispatched</span></div>
          <p style="margin-top:8px;font-size:0.9rem;">Simulated broadcast sent to: <strong>${escapeHtml(eventData.notified_contacts.map((contact) => contact.name).join(", "))}</strong></p>
        </div>`
      );
      await loadSosEvents();

      let overlay = $("#sosActiveOverlay");
      if (!overlay) {
        document.body.insertAdjacentHTML(
          "beforeend",
          `<div id="sosActiveOverlay" class="sos-overlay-active" role="alertdialog" aria-modal="true" aria-label="Emergency SOS Broadcast Active">
            <div class="sos-overlay-content">
              <div class="sos-overlay-icon">🚨</div>
              <h1>EMERGENCY BROADCAST ACTIVE</h1>
              <p>Simulated alert logged with emergency contacts and registered guardians.</p>
              <div class="dispatch-details">
                <p><strong>Incident ID:</strong> <span id="sosOverlayId">-</span></p>
                <p><strong>Notified Contacts:</strong> <span id="sosOverlayContacts">-</span></p>
                <p><strong>Status:</strong> Simulated dispatch recorded</p>
              </div>
              <button class="btn-cancel-sos" id="btnCancelSosOverlay">Deactivate Alarm</button>
            </div>
          </div>`
        );
        overlay = $("#sosActiveOverlay");
      }

      $("#sosOverlayId").textContent = eventData.id;
      $("#sosOverlayContacts").textContent = eventData.notified_contacts
        .map((c) => `${c.name} (${c.phone})`)
        .join(", ");
      overlay.style.display = "flex";

      $("#btnCancelSosOverlay").onclick = () => {
        overlay.style.display = "none";
      };
    } catch (error) {
      setHtml("sosResult", `<p class="empty">${escapeHtml(error.message)}</p>`);
    }
  });
}

// =========================================================================
// Guardian Emergency Contacts & Personal Guardians
// =========================================================================
async function loadGuardian() {
  const contactList = $("#guardianContactList");
  if (!contactList) return;
  try {
    const data = await api("/guardian");
    if (data.emergency_contacts && data.emergency_contacts.length) {
      contactList.innerHTML = data.emergency_contacts
        .map(
          (c) => `
        <div class="list-item border-accent" style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <div class="list-title"><span>${escapeHtml(c.name)}</span><span class="risk-badge risk-low">${escapeHtml(c.type.toUpperCase())}</span></div>
            <div class="list-meta">Phone: ${escapeHtml(c.phone)} | Priority: ${c.priority}</div>
          </div>
          <button class="danger compact btn-delete-contact" data-id="${escapeHtml(c.id)}">Delete</button>
        </div>
      `
        )
        .join("");

      $$(".btn-delete-contact", contactList).forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = btn.dataset.id;
          if (confirm("Are you sure you want to delete this contact?")) {
            try {
              await api(`/guardian/contacts/${id}`, { method: "DELETE" });
              await loadGuardian();
            } catch (err) {
              alert(err.message);
            }
          }
        });
      });
    } else {
      contactList.innerHTML = `<p class="empty">No emergency contacts registered.</p>`;
    }
  } catch (err) {
    contactList.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

function bindGuardianForm() {
  const form = $("#addContactForm");
  if (!form || form.dataset.bound) return;
  form.dataset.bound = "true";

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(form).entries());
    payload.id = "CON-" + Math.random().toString(36).slice(2, 11).toUpperCase();
    payload.priority = parseInt(payload.priority || "2", 10);

    try {
      await api("/guardian/contacts", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      form.reset();
      await loadGuardian();
    } catch (err) {
      alert(err.message);
    }
  });
}

async function loadSafetyTrends() {
  const trendsBody = $("#safetyTrendsTableBody");
  const weightsList = $("#timeWeightsList");
  if (!trendsBody && !weightsList) return;
  try {
    const data = await api("/safety-trends");

    if (trendsBody && data.trends) {
      trendsBody.innerHTML = data.trends
        .map((t) => {
          const risk = t.base_risk;
          const color = risk >= 0.75 ? "var(--red)" : risk >= 0.5 ? "var(--amber)" : "var(--green)";
          return `
            <tr>
              <td><strong>${escapeHtml(t.zone_name)}</strong></td>
              <td><span style="color:${color};font-weight:700;">${Math.round(risk * 100)}%</span></td>
              <td>${Math.round(t.cctv_coverage * 100)}%</td>
              <td>${t.police_eta_min} mins</td>
            </tr>
          `;
        })
        .join("");
    }

    if (weightsList && data.time_weights) {
      weightsList.innerHTML = Object.entries(data.time_weights)
        .map(([, bucket]) => {
          const risk = bucket.risk || 0.3;
          const level =
            risk >= 0.7
              ? "Critical Risk"
              : risk >= 0.5
                ? "High Risk"
                : risk >= 0.3
                  ? "Moderate Risk"
                  : "Low Risk";
          const tone = risk >= 0.7 ? "critical" : risk >= 0.5 ? "watch" : "";
          const hoursStr = `${bucket.hours[0]}:00 - ${bucket.hours[1]}:00`;
          return `
            <div class="list-item">
              <div class="list-title"><span>${escapeHtml(bucket.label)} (${hoursStr})</span><span>${Math.round(risk * 100)}%</span></div>
              <div class="bar"><div class="bar-fill ${tone}" style="width:${Math.round(risk * 100)}%"></div></div>
              <div class="list-meta">${level} period</div>
            </div>
          `;
        })
        .join("");
    }
  } catch (err) {
    if (trendsBody) trendsBody.innerHTML = `<tr><td colspan="4" class="empty">${escapeHtml(err.message)}</td></tr>`;
    if (weightsList) weightsList.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

async function loadProfile() {
  const form = $("#profileForm");
  if (!form) return;
  try {
    const data = await api("/profile");
    const p = data.profile || {};
    if (p.name) {
      form.querySelector('[name="name"]').value = p.name || "";
      form.querySelector('[name="email"]').value = p.email || "";
      form.querySelector('[name="phone"]').value = p.phone || "";
      form.querySelector('[name="gender"]').value = p.gender || "prefer_not_to_say";
      form.querySelector('[name="home_location"]').value = p.home_location || "";
      form.querySelector('[name="work_location"]').value = p.work_location || "";
      form.querySelector('[name="blood_group"]').value = p.blood_group || "";
    }
  } catch (err) {
    console.error("Profile load error:", err);
  }
}

function bindProfileForm() {
  const form = $("#profileForm");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const resultEl = $("#profileResult");
    try {
      const payload = Object.fromEntries(new FormData(form).entries());
      await api("/profile", { method: "POST", body: JSON.stringify(payload) });
      if (resultEl) {
        resultEl.innerHTML = `<div class="list-item border-green">Profile saved successfully!</div>`;
      }
    } catch (error) {
      if (resultEl) resultEl.innerHTML = `<p class="empty">${escapeHtml(error.message)}</p>`;
    }
  });
}

async function loadGuardians() {
  const listEl = $("#guardiansList");
  const counterEl = $("#guardiansCounter");
  if (!listEl) return;
  try {
    const data = await api("/guardians");
    const guardians = data.guardians || [];
    if (counterEl) counterEl.textContent = `${guardians.length} / ${data.max}`;

    if (guardians.length) {
      listEl.innerHTML = guardians
        .map(
          (g) => `
        <div class="list-item border-accent" style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <div class="list-title"><span>${escapeHtml(g.name)}</span><span class="risk-badge risk-low">${escapeHtml(g.relationship)}</span></div>
            <div class="list-meta">Phone: ${escapeHtml(g.phone)}</div>
          </div>
          <button class="danger compact btn-remove-guardian" data-id="${escapeHtml(g.id)}">Remove</button>
        </div>
      `
        )
        .join("");

      $$(".btn-remove-guardian", listEl).forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (confirm("Remove this guardian?")) {
            try {
              await api(`/guardians/${btn.dataset.id}`, { method: "DELETE" });
              await loadGuardians();
            } catch (err) {
              alert(err.message);
            }
          }
        });
      });
    } else {
      listEl.innerHTML = `<p class="empty">No guardians added yet. Add up to 5 emergency contacts.</p>`;
    }
  } catch (err) {
    listEl.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

function bindGuardiansForm() {
  const form = $("#addGuardianForm");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const payload = Object.fromEntries(new FormData(form).entries());
      await api("/guardians", { method: "POST", body: JSON.stringify(payload) });
      form.reset();
      await loadGuardians();
    } catch (err) {
      alert(err.message);
    }
  });
}

// =========================================================================
// Live Tracking Page (#trackingMap)
// =========================================================================
let trackingMap = null;
let userMarker = null;
let userAccuracyCircle = null;
let trackingWatchId = null;

function initLiveTracking() {
  const mapContainer = $("#trackingMap");
  if (!mapContainer || typeof L === "undefined") return;

  trackingMap = L.map("trackingMap").setView([12.9716, 77.5946], 13);
  const tileLayer = UrbanShieldMaps.createTileLayer();
  tileLayer.addTo(trackingMap);
  UrbanShieldMaps.register("trackingMap", trackingMap, tileLayer);

  const statusEl = $("#trackingStatus");
  const coordsEl = $("#trackingCoords");
  const startBtn = $("#btnStartLiveTracking");

  if (statusEl) {
    statusEl.textContent = "Ready — click Start Live GPS or click a zone";
    statusEl.className = "tracking-status fallback";
  }

  const startWatch = () => {
    if (!navigator.geolocation) {
      if (statusEl) statusEl.textContent = "Geolocation not supported — click a zone on the map";
      if (coordsEl) coordsEl.textContent = "12.9716, 77.5946 (default)";
      return;
    }
    if (trackingWatchId !== null) {
      navigator.geolocation.clearWatch(trackingWatchId);
    }
    if (statusEl) {
      statusEl.textContent = "Acquiring GPS signal…";
      statusEl.className = "tracking-status";
    }
    trackingWatchId = navigator.geolocation.watchPosition(
      (pos) => {
        const { latitude, longitude, accuracy } = pos.coords;
        const roundedAcc = Math.round(accuracy || 0);
        if (coordsEl) {
          coordsEl.textContent = `${latitude.toFixed(5)}, ${longitude.toFixed(5)} (±${roundedAcc}m)`;
        }
        if (statusEl) {
          statusEl.textContent = `Live GPS Active (±${roundedAcc}m)`;
          statusEl.className = "tracking-status active";
        }
        if (userMarker) {
          userMarker.setLatLng([latitude, longitude]);
        } else {
          userMarker = L.marker([latitude, longitude])
            .addTo(trackingMap)
            .bindPopup(`<strong>You are here</strong><br/>Accuracy: ±${roundedAcc}m`)
            .openPopup();
        }
        if (userAccuracyCircle) {
          userAccuracyCircle.setLatLng([latitude, longitude]).setRadius(Math.max(roundedAcc, 20));
        } else {
          userAccuracyCircle = L.circle([latitude, longitude], {
            radius: Math.max(roundedAcc, 20),
            color: getCssVar("--blue", "#1d4ed8"),
            fillColor: getCssVar("--blue", "#1d4ed8"),
            fillOpacity: 0.14,
            weight: 2,
          }).addTo(trackingMap);
        }
        trackingMap.setView([latitude, longitude], 15);
      },
      () => {
        if (statusEl) {
          statusEl.textContent = "Location denied/unavailable — click a zone on the map";
          statusEl.className = "tracking-status fallback";
        }
        if (coordsEl) coordsEl.textContent = "12.9716, 77.5946 (Bengaluru center)";
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 15000 }
    );
  };

  if (startBtn) {
    startBtn.addEventListener("click", startWatch);
  }

  // Load zone overlays
  const red = getCssVar("--red", "#b91c1c");
  const amber = getCssVar("--amber", "#b45309");
  const green = getCssVar("--green", "#047857");

  (appState.fullZones || []).forEach((z) => {
    const risk = z.crime_index || 0.3;
    const color = risk >= 0.6 ? red : risk >= 0.4 ? amber : green;
    L.circle([z.lat, z.lng], { color, fillColor: color, fillOpacity: 0.18, radius: 400 }).addTo(trackingMap);
    L.marker([z.lat, z.lng], { opacity: 0.85 })
      .addTo(trackingMap)
      .bindPopup(`<strong>${escapeHtml(z.name)}</strong><br/>Crime Index: ${Math.round(risk * 100)}%`);
  });
}

// =========================================================================
// Mobility Services & Emergency Hub (#emergencyMap)
// =========================================================================
async function loadMobility() {
  const metroEl = $("#metroList");
  const busEl = $("#busList");
  const cabEl = $("#cabList");
  if (!metroEl && !busEl && !cabEl) return;

  try {
    const data = await api("/mobility");

    if (metroEl) {
      metroEl.innerHTML = (data.metro_stations || [])
        .map(
          (s) => `
        <div class="list-item border-metro">
          <div class="list-title"><span>${escapeHtml(s.name)}</span><span class="risk-badge badge-metro">${escapeHtml(s.line)}</span></div>
          <div class="list-meta">Zone: ${escapeHtml(s.zone_id.replaceAll("_", " "))}</div>
        </div>
      `
        )
        .join("");
    }

    if (busEl) {
      busEl.innerHTML = (data.bus_stops || [])
        .map(
          (s) => `
        <div class="list-item border-bus">
          <div class="list-title"><span>${escapeHtml(s.name)}</span><span class="risk-badge badge-bus">Every ${s.frequency_min} min</span></div>
          <div class="list-meta">Routes: ${s.routes.map(escapeHtml).join(", ")}</div>
        </div>
      `
        )
        .join("");
    }

    if (cabEl) {
      const zones = Object.entries(data.cab_services || {});
      cabEl.innerHTML = zones
        .map(([zoneId, info]) => {
          const borderClass =
            info.surge_level === "critical"
              ? "border-red"
              : info.surge_level === "high"
                ? "border-amber"
                : "border-green";
          const badgeClass =
            info.surge_level === "critical"
              ? "risk-critical"
              : info.surge_level === "high"
                ? "risk-moderate"
                : "risk-low";
          return `
            <div class="list-item ${borderClass}">
              <div class="list-title">
                <span>${escapeHtml(zoneId.replaceAll("_", " "))}</span>
                <span class="risk-badge ${badgeClass}">${escapeHtml(info.surge_level.toUpperCase())}</span>
              </div>
              <div class="list-meta">
                Cab: ${info.cab_available ? "Available" : "Unavailable"} | Auto: ${info.auto_available ? "Available" : "Unavailable"} | Wait: ~${info.avg_wait_min} min
              </div>
            </div>
          `;
        })
        .join("");
    }
  } catch (err) {
    if (metroEl) metroEl.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

let emergencyMap = null;
async function loadEmergencyHub() {
  const policeEl = $("#policeList");
  const hospitalEl = $("#hospitalList");
  const helplinesEl = $("#helplinesList");
  if (!policeEl && !hospitalEl) return;

  try {
    const data = await api("/emergency-services");

    if (policeEl) {
      policeEl.innerHTML = (data.police_stations || [])
        .map(
          (s) => `
        <div class="list-item border-bus">
          <div class="list-title"><span>${escapeHtml(s.name)}</span></div>
          <div class="list-meta">Phone: ${escapeHtml(s.phone)} | Zone: ${escapeHtml(s.zone_id.replaceAll("_", " "))}</div>
        </div>
      `
        )
        .join("");
    }

    if (hospitalEl) {
      hospitalEl.innerHTML = (data.hospitals || [])
        .map(
          (h) => `
        <div class="list-item border-green">
          <div class="list-title">
            <span>${escapeHtml(h.name)}</span>
            ${h.trauma_center ? '<span class="risk-badge risk-critical">TRAUMA</span>' : ""}
          </div>
          <div class="list-meta">Phone: ${escapeHtml(h.phone)} | Zone: ${escapeHtml(h.zone_id.replaceAll("_", " "))}</div>
        </div>
      `
        )
        .join("");
    }

    if (helplinesEl && data.helplines) {
      const icons = {
        police: "👮",
        emergency: "🆘",
        women_helpline: "🚺",
        ambulance: "🚑",
        fire: "🚒",
        child_helpline: "👶",
      };
      helplinesEl.innerHTML = Object.entries(data.helplines)
        .map(
          ([key, number]) => `
        <div class="helpline-card">
          <span class="helpline-icon">${icons[key] || "📞"}</span>
          <span class="helpline-label">${escapeHtml(key.replaceAll("_", " "))}</span>
          <span class="helpline-number">${escapeHtml(number)}</span>
        </div>
      `
        )
        .join("");
    }

    const mapContainer = $("#emergencyMap");
    if (mapContainer && typeof L !== "undefined") {
      if (emergencyMap) {
        UrbanShieldMaps.unregister("emergencyMap");
        emergencyMap.remove();
      }
      emergencyMap = L.map("emergencyMap").setView([12.9716, 77.5946], 11);
      const tileLayer = UrbanShieldMaps.createTileLayer();
      tileLayer.addTo(emergencyMap);
      UrbanShieldMaps.register("emergencyMap", emergencyMap, tileLayer);

      (data.police_stations || []).forEach((s) => {
        L.marker([s.lat, s.lng])
          .addTo(emergencyMap)
          .bindPopup(`<strong>Police: ${escapeHtml(s.name)}</strong><br/>Phone: ${escapeHtml(s.phone)}`);
      });
      (data.hospitals || []).forEach((h) => {
        L.marker([h.lat, h.lng])
          .addTo(emergencyMap)
          .bindPopup(
            `<strong>Hospital: ${escapeHtml(h.name)}</strong><br/>Phone: ${escapeHtml(h.phone)}${
              h.trauma_center ? "<br/>Trauma Center" : ""
            }`
          );
      });
    }
  } catch (err) {
    if (policeEl) policeEl.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

// =========================================================================
// Command Center Widgets
// =========================================================================
async function loadCommandCenter() {
  const widgetGrid = $("#commandCenterWidgets");
  if (!widgetGrid) return;
  try {
    const data = await api("/command-center");
    const s = data.status;
    widgetGrid.innerHTML = `
      <div class="widget-card">
        <div class="widget-icon">🛡️</div>
        <div class="widget-label">City Safety Score</div>
        <div class="widget-value" style="color:${s.city_safety_score >= 0.7 ? "var(--green)" : s.city_safety_score >= 0.5 ? "var(--amber)" : "var(--red)"}">${Math.round(s.city_safety_score * 100)}%</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">📍</div>
        <div class="widget-label">Monitoring Zones</div>
        <div class="widget-value">${s.total_zones}</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">⚠️</div>
        <div class="widget-label">Danger Zones</div>
        <div class="widget-value" style="color:var(--red)">${s.active_danger_zones}</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">📋</div>
        <div class="widget-label">Total Incidents</div>
        <div class="widget-value">${s.total_incidents}</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">👥</div>
        <div class="widget-label">Guardians</div>
        <div class="widget-value">${s.guardian_count} / ${s.max_guardians}</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">👤</div>
        <div class="widget-label">Profile</div>
        <div class="widget-value" style="font-size:0.95rem;">${escapeHtml(s.profile_name)}</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">🚔</div>
        <div class="widget-label">Police Stations</div>
        <div class="widget-value">${s.police_stations_count}</div>
      </div>
      <div class="widget-card">
        <div class="widget-icon">🏥</div>
        <div class="widget-label">Hospitals</div>
        <div class="widget-value">${s.hospitals_count}</div>
      </div>
    `;
  } catch (err) {
    widgetGrid.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

// =========================================================================
// All-India Topbar Selector (28 States + 8 UTs) & H3 Six-Zone Overlay
// =========================================================================
const envOverlayState = {
  h3Layer: null,
  infraLayers: {},
  currentGridData: null,
};

function populateHourSelector() {
  const sel = $("#envHourSelect");
  if (!sel || sel.options.length > 0) return;
  const nowHour = new Date().getHours();
  for (let h = 0; h < 24; h++) {
    const opt = document.createElement("option");
    opt.value = String(h);
    opt.textContent = `${String(h).padStart(2, "0")}:00`;
    if (h === nowHour) opt.selected = true;
    sel.appendChild(opt);
  }
  sel.addEventListener("change", () => {
    if (appState.selectedPlaceSlug) {
      loadAndRenderPlaceGrid(appState.selectedPlaceSlug, Number(sel.value));
    }
  });
}

function clearEnvLayers() {
  if (!mapInstance) return;
  if (envOverlayState.h3Layer && mapInstance.hasLayer(envOverlayState.h3Layer)) {
    mapInstance.removeLayer(envOverlayState.h3Layer);
  }
  envOverlayState.h3Layer = null;
  Object.values(envOverlayState.infraLayers).forEach((layer) => {
    if (layer && mapInstance.hasLayer(layer)) {
      mapInstance.removeLayer(layer);
    }
  });
  envOverlayState.infraLayers = {};
}

function syncInfraLayerVisibility() {
  if (!mapInstance) return;
  $$("[data-infra-layer]").forEach((checkbox) => {
    const key = checkbox.dataset.infraLayer;
    const layer = key === "h3_grid" ? envOverlayState.h3Layer : envOverlayState.infraLayers[key];
    if (!layer) return;
    if (checkbox.checked) {
      if (!mapInstance.hasLayer(layer)) layer.addTo(mapInstance);
    } else if (mapInstance.hasLayer(layer)) {
      mapInstance.removeLayer(layer);
    }
  });
}

function bindInfraLayerToggles() {
  $$("[data-infra-layer]").forEach((checkbox) => {
    if (checkbox.dataset.bound) return;
    checkbox.dataset.bound = "true";
    checkbox.addEventListener("change", syncInfraLayerVisibility);
  });
}

function renderFactorRows(factors = {}) {
  return Object.entries(factors)
    .map(([name, info]) => {
      const src = info.source || "unobserved";
      const conf = info.confidence || "low";
      return `<div style="margin-top:4px;font-size:0.78rem;">
        <strong>${escapeHtml(name.replaceAll("_", " "))}:</strong> ${Math.round((info.risk || 0) * 100)}%
        <span class="source-badge ${escapeHtml(src)}">${escapeHtml(src)}</span>
        <span class="source-badge">${escapeHtml(conf)} conf</span>
        <div style="opacity:0.85;">${escapeHtml(info.detail || "")}</div>
      </div>`;
    })
    .join("");
}

async function loadAndRenderPlaceGrid(slug, hourOverride = null) {
  const noticeEl = $("#onboardNotice");
  const titleEl = $("#envIndexTitle");
  const subtitleEl = $("#envPlaceSubtitle");
  const attrEl = $("#envAttributions");

  if (!mapInstance || typeof L === "undefined") return;

  const hourSel = $("#envHourSelect");
  const hour = hourOverride !== null ? hourOverride : hourSel ? Number(hourSel.value) : new Date().getHours();

  try {
    const grid = await api(`/india/places/${encodeURIComponent(slug)}/grid?hour=${hour}`);
    envOverlayState.currentGridData = grid;
    clearEnvLayers();

    if (noticeEl) noticeEl.style.display = "none";
    if (titleEl) {
      titleEl.textContent = `Environmental Safety Risk Index — ${grid.place.name} (${grid.place.state_iso})`;
    }
    if (subtitleEl) {
      const w = grid.weather || {};
      const wText =
        w.temperature_c !== null && w.temperature_c !== undefined
          ? `Weather: ${w.temperature_c}°C, precip ${w.precipitation_mm ?? 0} mm (${w.source})`
          : "Weather: unobserved";
      subtitleEl.textContent = `${grid.place.h3_cell_count} H3 Res-8 cells • ${String(grid.hour).padStart(2, "0")}:00 • ${wText} • Physical & civic risk index (not crime prediction)`;
    }
    if (attrEl && Array.isArray(grid.attributions)) {
      attrEl.innerHTML = grid.attributions.map((a) => `<span>${escapeHtml(a)}</span>`).join("");
    }

    // Render H3 GeoJSON FeatureCollection
    envOverlayState.h3Layer = L.geoJSON(grid, {
      style: (feature) => {
        const color = feature?.properties?.zone_color || "#EAB308";
        return {
          color,
          fillColor: color,
          weight: 1,
          opacity: 0.8,
          fillOpacity: 0.42,
        };
      },
      onEachFeature: (feature, layer) => {
        const p = feature.properties || {};
        layer.bindPopup(`
          <div style="font-family:'Inter',sans-serif;max-width:280px;">
            <strong style="font-size:0.94rem;">${escapeHtml(p.index_name || "Environmental Safety Risk Index")}</strong><br/>
            <span style="display:inline-block;margin:4px 0;padding:2px 8px;border-radius:999px;color:#fff;font-weight:700;font-size:0.75rem;background:${escapeHtml(p.zone_color || "#EAB308")};">${escapeHtml(p.zone_label || p.zone_code)} (${Math.round((p.score || 0) * 100)}%)</span>
            <span style="font-size:0.76rem;opacity:0.85;"> • 4-band: ${escapeHtml(p.risk_level || "")} • Conf: ${Math.round((p.confidence || 0) * 100)}%</span>
            <div style="font-size:0.76rem;margin-top:4px;opacity:0.85;">H3 Cell: <code>${escapeHtml(p.h3_index || "")}</code></div>
            ${renderFactorRows(p.factors)}
          </div>
        `);
      },
    });

    // Build toggleable infrastructure layers
    const infraStyles = {
      police: { label: "Police", color: getCssVar("--blue", "#1d4ed8"), radius: 6 },
      hospitals: { label: "Hospital", color: getCssVar("--green", "#047857"), radius: 6 },
      fire_stations: { label: "Fire Station", color: getCssVar("--red", "#b91c1c"), radius: 6 },
      transit_stops: { label: "Transit Stop", color: getCssVar("--purple", "#6d28d9"), radius: 4 },
      airports_ports: { label: "Hub / Port / Airport", color: getCssVar("--amber", "#b45309"), radius: 7 },
    };

    const infra = grid.infrastructure || {};
    Object.entries(infraStyles).forEach(([bucket, style]) => {
      const group = L.layerGroup();
      (infra[bucket] || []).forEach((item) => {
        L.circleMarker([item.lat, item.lng], {
          radius: style.radius,
          color: style.color,
          fillColor: style.color,
          fillOpacity: 0.9,
          weight: 2,
        })
          .addTo(group)
          .bindPopup(
            `<strong>${escapeHtml(style.label)}: ${escapeHtml(item.name)}</strong><br/>Type: ${escapeHtml(
              item.kind || bucket
            )}<br/><span class="source-badge observed">observed</span> (OpenStreetMap)`
          );
      });
      envOverlayState.infraLayers[bucket] = group;
    });

    syncInfraLayerVisibility();

    if (Array.isArray(grid.place.bbox) && grid.place.bbox.length === 4) {
      const [minLat, minLng, maxLat, maxLng] = grid.place.bbox;
      mapInstance.fitBounds(
        [
          [minLat, minLng],
          [maxLat, maxLng],
        ],
        { padding: [24, 24] }
      );
    } else if (Array.isArray(grid.place.center) && grid.place.center.length === 2) {
      mapInstance.setView(grid.place.center, 12);
    }
  } catch (err) {
    if (noticeEl) {
      noticeEl.style.display = "block";
      noticeEl.textContent = `Could not load place grid: ${err.message}`;
    }
  }
}

function showRegionOnboardingState(region) {
  clearEnvLayers();
  const noticeEl = $("#onboardNotice");
  const titleEl = $("#envIndexTitle");
  const subtitleEl = $("#envPlaceSubtitle");

  if (titleEl) {
    titleEl.textContent = `All-India Navigation — ${region.name} (${region.iso_code})`;
  }
  if (subtitleEl) {
    subtitleEl.textContent = `Capital: ${region.capital} • ERSS Helpline: ${region.erss_number} • Geofabrik extract: ${region.geofabrik_extract}`;
  }
  if (noticeEl) {
    noticeEl.style.display = "block";
    noticeEl.innerHTML = `
      <strong>${escapeHtml(region.name)} (${escapeHtml(region.iso_code)}) is ready to onboard.</strong>
      No fabricated safety scores are shown for un-onboarded regions. Run the reusable H3 Res-8 onboarder with real OSM + WorldPop data:
      <code>${escapeHtml(region.onboarding_command)}</code>
    `;
  }

  if (mapInstance && Array.isArray(region.bbox) && region.bbox.length === 4) {
    const [minLat, minLng, maxLat, maxLng] = region.bbox;
    mapInstance.fitBounds(
      [
        [minLat, minLng],
        [maxLat, maxLng],
      ],
      { padding: [24, 24] }
    );
  }
}

async function initAllIndiaSwitcher() {
  const headerActions = $(".header-actions");
  if (!headerActions) return;

  try {
    const [regionsRes, placesRes] = await Promise.all([api("/india/regions"), api("/india/places")]);
    appState.indiaRegions = regionsRes.regions || [];
    appState.indiaPlaces = placesRes.places || [];

    if (!appState.indiaRegions.length) return;

    const switcher = document.createElement("div");
    switcher.className = "india-switcher";
    switcher.setAttribute("aria-label", "All-India State and Place Selector");
    switcher.innerHTML = `
      <select id="indiaStateSelect" aria-label="Select Indian State or Union Territory"></select>
      <span class="india-switcher-arrow" aria-hidden="true">&rarr;</span>
      <select id="indiaPlaceSelect" aria-label="Select Onboarded Place"></select>
    `;
    headerActions.insertBefore(switcher, headerActions.firstChild);

    const stateSel = $("#indiaStateSelect");
    const placeSel = $("#indiaPlaceSelect");

    const states = appState.indiaRegions.filter((r) => r.type === "state");
    const uts = appState.indiaRegions.filter((r) => r.type === "ut");

    const buildGroup = (label, list) =>
      `<optgroup label="${escapeHtml(label)}">${list
        .map((r) => {
          const tag = r.onboarded_count > 0 ? ` (${r.onboarded_count} onboarded)` : "";
          return `<option value="${escapeHtml(r.iso_code)}">${escapeHtml(r.name)}${tag}</option>`;
        })
        .join("")}</optgroup>`;

    stateSel.innerHTML = buildGroup(`States (${states.length})`, states) + buildGroup(`Union Territories (${uts.length})`, uts);

    let savedState = "IN-KA";
    let savedPlace = "bengaluru";
    try {
      savedState = localStorage.getItem("urbanshield_state") || savedState;
      savedPlace = localStorage.getItem("urbanshield_place") || savedPlace;
    } catch (_) {}

    const syncPlaceDropdown = (isoCode, preferredPlace = null) => {
      const region = appState.indiaRegions.find((r) => r.iso_code === isoCode) || appState.indiaRegions[0];
      appState.selectedStateIso = region.iso_code;
      const onboarded = region.onboarded_places || [];

      if (onboarded.length) {
        placeSel.innerHTML = onboarded
          .map((p) => `<option value="${escapeHtml(p.slug)}">${escapeHtml(p.name)} (Onboarded • ${p.h3_cell_count} H3)</option>`)
          .join("");
        const chosen = onboarded.some((p) => p.slug === preferredPlace) ? preferredPlace : onboarded[0].slug;
        placeSel.value = chosen;
        appState.selectedPlaceSlug = chosen;
      } else {
        placeSel.innerHTML = `<option value="">Ready to onboard via onboard_place.py</option>`;
        appState.selectedPlaceSlug = null;
      }

      try {
        localStorage.setItem("urbanshield_state", region.iso_code);
        localStorage.setItem("urbanshield_place", appState.selectedPlaceSlug || "");
      } catch (_) {}

      if (mapInstance) {
        if (appState.selectedPlaceSlug) {
          loadAndRenderPlaceGrid(appState.selectedPlaceSlug);
        } else {
          showRegionOnboardingState(region);
        }
      }
    };

    stateSel.value = appState.indiaRegions.some((r) => r.iso_code === savedState) ? savedState : "IN-KA";
    syncPlaceDropdown(stateSel.value, savedPlace);

    stateSel.addEventListener("change", () => {
      syncPlaceDropdown(stateSel.value, null);
    });

    placeSel.addEventListener("change", () => {
      const slug = placeSel.value || null;
      appState.selectedPlaceSlug = slug;
      try {
        localStorage.setItem("urbanshield_place", slug || "");
      } catch (_) {}
      if (slug) {
        loadAndRenderPlaceGrid(slug);
      }
    });
  } catch (err) {
    console.warn("All-India switcher unavailable:", err);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  try {
    initTheme();
    initClock();
    initHeaderLocationBadge();
    initDepartureTimeInputs();
    populateHourSelector();
    bindInfraLayerToggles();
    await loadZones();
    bindLocationButtons();
    bindRouteForms();
    bindIncidentForm();
    bindSosForm();
    bindGuardianForm();
    bindProfileForm();
    bindGuardiansForm();
    await loadDashboard();
    await initAllIndiaSwitcher();
    await loadIncidents();
    await loadCommandCenter();
    await loadSosContacts();
    await loadSosEvents();
    await loadGuardian();
    await loadGuardians();
    await loadProfile();
    await loadSafetyTrends();
    await loadMobility();
    await loadEmergencyHub();
    initLiveTracking();
    const autoForm = document.querySelector("form[data-auto-run]");
    if (autoForm) autoForm.requestSubmit();
  } catch (error) {
    document.body.insertAdjacentHTML(
      "beforeend",
      `<div class="shell"><p class="empty">${escapeHtml(error.message)}</p></div>`
    );
  }
});
