/* 스마트 캠퍼스 관제실 — 대시보드
 *
 * 데이터 흐름
 *   로그인(JWT) → GET /overview(기기·최신값·경보) · /readings(최근 5분 그래프) · /stats
 *   실시간: EventSource /api/v1/events?token=…  (reading · status · alert)
 *   주기: 1초 화면 갱신(경과 시간), 3초 /stats, 15초 /overview 재동기화
 * 화면의 "위험(빨강)" 기준은 서버 경보 규칙(계약 5절)과 같은 임계값을 쓴다.
 * 화면은 처음에 한 번 만들고, 이후에는 바뀐 부분만 고친다 (버튼 클릭이 다시 그리기에 씹히지 않게).
 */
"use strict";

const API = "/api/v1";
const HISTORY_MS = 5 * 60 * 1000;
const TYPE_ORDER = ["env", "co2", "occupancy", "power", "door", "imu", "vent"];
const TYPE_KO = { env: "온습도", co2: "CO2", occupancy: "사람 수", power: "전력",
  door: "출입문", imu: "낙상 감지", vent: "환기장치" };
const TYPE_EMO = { env: "🌡️", co2: "💨", occupancy: "👥", power: "⚡", door: "🚪", imu: "🧍", vent: "🌀" };
const ALERT_TITLE = { overheat: "🔥 너무 더워요!", co2_high: "💨 공기가 나빠요!", overload: "⚡ 전기 과부하!",
  over_capacity: "👥 정원 초과!", door_open_long: "🚪 문이 너무 오래 열려 있어요!", fall: "🆘 낙상 감지!" };
const ALERT_KO = { overheat: "과열", co2_high: "CO2 높음", overload: "전력 과부하",
  over_capacity: "정원 초과", door_open_long: "문 장시간 열림", fall: "낙상" };
const ALERT_RULE = { overheat: "온도 ≥ 30°C", co2_high: "CO2 ≥ 2500ppm", overload: "전력 ≥ 600W",
  over_capacity: "인원 > 정원", door_open_long: "문 120초 이상 열림", fall: "충격 ≥ 2.5g" };
const ALERT_KIND = { overheat: "env", co2_high: "co2", overload: "power", over_capacity: "occupancy", door_open_long: "door", fall: "imu" };
const SUSPECT_KO = { stuck: "🧊 값 고착 의심", skew: "🕒 시계 어긋남", flapping: "📶 연결 불안정" };
const REASON_KO = { bad_json: "깨진 JSON (잘린 메시지)", missing_field: "필수 항목 빠짐",
  bad_type: "숫자 자리에 글자", out_of_range: "말이 안 되는 값 (범위 밖)" };
const ROOM_KO = { gym: "체육관", lounge: "라운지", lab: "실습실", r: "강의실", room: "강의실", hall: "강당",
  lib: "도서관", library: "도서관", office: "사무실", cafe: "카페", lobby: "로비", class: "교실", seminar: "세미나실" };

const S = {
  token: null, role: null, user: null, meta: null,
  devices: new Map(), series: new Map(), alerts: [], newAlerts: new Set(),
  stats: null, offset: 0, es: null, live: false, lastEventAt: 0, latencies: [],
  pending: new Set(), timers: [], sound: true, ac: null, alarmQueue: 0,
  tiles: new Map(), roomEls: new Map(), layoutSig: "", tab: "alerts",
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const now = () => Date.now() + S.offset;
const hms = (ms) => ms ? new Date(ms).toLocaleTimeString("ko-KR", { hour12: false }) : "-";
const ago = (ms) => { const s = Math.max(0, (now() - ms) / 1000); return s < 60 ? `${s.toFixed(0)}초 전` : `${Math.floor(s / 60)}분 전`; };
function sget(k) { try { return sessionStorage.getItem(k); } catch (_) { return null; } }
function sset(k, v) { try { v === null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch (_) {} }

function roomLabel(code) {
  const m = /^([a-zA-Z]+)(\d*)$/.exec(code || "");
  const ko = m && ROOM_KO[m[1].toLowerCase()];
  return ko ? `${ko}${m[2] ? " " + m[2] : ""}` : code;
}

/* ── API ─────────────────────────────────────────────────────── */
async function api(path, opts = {}) {
  const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
  if (S.token) headers.Authorization = `Bearer ${S.token}`;
  const res = await fetch(API + path, Object.assign({}, opts, { headers }));
  if (res.status === 401 && S.token) { logout("로그인이 만료됐어요. 다시 로그인해 주세요."); throw new Error("401"); }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(body.detail || res.status); e.status = res.status; throw e; }
  return body;
}

/* ── 로그인 ──────────────────────────────────────────────────── */
$("login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("login-error").textContent = "";
  unlockAudio();
  try {
    const r = await api("/auth/login", { method: "POST",
      body: JSON.stringify({ username: $("login-user").value.trim(), password: $("login-pw").value }) });
    S.token = r.access_token;
    sset("token", S.token);
    boot();
  } catch (e) {
    $("login-error").textContent = e.status === 401 ? "아이디 또는 비밀번호가 틀렸어요." : "로그인에 실패했어요. 서버를 확인해 주세요.";
  }
});
$("logout").addEventListener("click", () => logout());

function logout(msg) {
  if (S.es) S.es.close();
  S.timers.forEach(clearInterval); S.timers = [];
  S.token = null; sset("token", null);
  S.devices.clear(); S.series.clear(); S.alerts = []; S.tiles.clear(); S.roomEls.clear(); S.layoutSig = "";
  $("rooms").innerHTML = "";
  $("who").hidden = true; $("logout").hidden = true;
  $("login").hidden = false;
  $("login-error").textContent = msg || "";
  $("login-pw").value = "";
}

async function boot() {
  try { S.meta = await api("/meta"); } catch (_) { return; }
  S.role = S.meta.role; S.user = S.meta.user;
  $("login").hidden = true;
  $("who").hidden = false; $("logout").hidden = false;
  $("who-name").textContent = S.user;
  $("who-role").textContent = S.role === "manager" ? "👑 관리자" : "👀 보기 전용";
  $("who-role").className = `role ${S.role}`;
  $("prefix-line").textContent = `토픽 ${S.meta.topic_prefix} · 학번 ${S.meta.student_id || "-"}`;
  await syncOverview();
  await loadHistory();
  refreshStats();
  connectSSE();
  S.timers.push(setInterval(render, 1000));
  document.body.classList.add("coach");                      // 처음 3초: 📈 버튼이 반짝이며 "눌러 보세요"
  setTimeout(() => document.body.classList.remove("coach"), 3000);
  S.timers.push(setInterval(refreshStats, 3000));
  S.timers.push(setInterval(syncOverview, 15000));
  render();
}

async function syncOverview() {
  const ov = await api("/overview").catch(() => null);
  if (!ov) return;
  S.offset = ov.server_time - Date.now();
  for (const d of ov.devices) S.devices.set(d.device_id, Object.assign(S.devices.get(d.device_id) || {}, d));
  const known = new Set(S.alerts.map((a) => a.alert_id));
  for (const a of ov.alerts) if (!known.has(a.alert_id)) S.alerts.push(a);
  S.alerts.sort((a, b) => b.created_at - a.created_at);
  if (typeof ov.alert_total === "number") S.alertTotal = ov.alert_total;   // 목록은 최근 30건만 받으므로 전체 건수는 따로
  renderAlerts();
  render();
}

async function loadHistory() {
  const from = Math.floor(now() - HISTORY_MS);
  await Promise.all([...S.devices.values()].filter((d) => d.type !== "imu").map(async (d) => {
    try {
      const r = await api(`/readings?device_id=${encodeURIComponent(d.device_id)}&from=${from}&limit=2000`);
      S.series.set(d.device_id, r.items.map((it) => [it.received_at, metric(d.type, it.data)]).filter((x) => x[1] !== null));
    } catch (_) {}
  }));
}

async function refreshStats() {
  try { S.stats = await api("/stats"); renderQuality(); renderCmds(); } catch (_) {}
}

/* ── 실시간 (SSE) ────────────────────────────────────────────── */
function connectSSE() {
  if (S.es) S.es.close();
  const es = new EventSource(`${API}/events?token=${encodeURIComponent(S.token)}`);   // 계약: ?token= 으로 인증
  S.es = es;
  es.onopen = () => { S.live = true; renderTop(); };
  es.onerror = () => { S.live = false; renderTop(); api("/meta").catch(() => {}); };
  es.addEventListener("reading", (e) => onReading(JSON.parse(e.data)));
  es.addEventListener("status", (e) => {
    const m = JSON.parse(e.data), d = ensure(m);
    if (m.status === "offline" && d.status !== "offline") d.offline_at = Date.now();
    if (m.status !== "offline") d.offline_at = null;
    d.status = m.status; if (m.last_seen) d.last_seen = m.last_seen;
    S.lastEventAt = Date.now(); scheduleRender();
  });
  es.addEventListener("alert", (e) => onAlert(JSON.parse(e.data)));
}

function ensure(m) {
  let d = S.devices.get(m.device_id);
  if (!d) { d = { device_id: m.device_id, type: m.type, room: m.room, status: "online" }; S.devices.set(m.device_id, d); }
  if (m.room) d.room = m.room;
  if (m.type) d.type = m.type;
  return d;
}

function onReading(m) {
  const d = ensure(m);
  d.data = m.data; d.seq = m.seq; d.last_seen = m.received_at; d.suspect = m.suspect || [];
  if (d.status !== "offline") d.status = "online";
  const v = metric(d.type, m.data);
  if (v !== null) {
    const arr = S.series.get(d.device_id) || [];
    arr.push([m.received_at, v]);
    const cut = now() - HISTORY_MS;
    while (arr.length && arr[0][0] < cut) arr.shift();
    S.series.set(d.device_id, arr);
  }
  S.latencies.push(Math.max(0, now() - m.received_at));
  if (S.latencies.length > 200) S.latencies.shift();
  S.lastEventAt = Date.now();
  scheduleRender();
}

let renderTimer = null;
function scheduleRender() {           // 이벤트가 몰려도 0.3초에 한 번만 그린다
  if (renderTimer) return;
  renderTimer = setTimeout(() => { renderTimer = null; render(); }, 300);
}

/* ── 경보 팝업 ───────────────────────────────────────────────── */
function onAlert(a) {
  if (S.alerts.some((x) => x.alert_id === a.alert_id)) return;
  S.alerts.unshift(a);
  if (typeof S.alertTotal === "number") S.alertTotal += 1;
  S.newAlerts.add(a.alert_id);
  renderAlerts();
  showAlarm(a);
  render();
}

function showAlarm(a) {
  const dlg = $("alarm");
  if (dlg.open) S.alarmQueue += 1; else S.alarmQueue = 0;
  $("alarm-title").textContent = ALERT_TITLE[a.type] || "경보 발생!";
  $("alarm-where").textContent = `📍 ${roomLabel(a.room)} (${a.room}) · ${a.device_id}`;
  $("alarm-msg").textContent = a.message || "";
  $("alarm-meta").textContent = `시작 ${hms(a.started_at)} → 경보 ${hms(a.created_at)} · 탐지까지 ${((a.created_at - a.started_at) / 1000).toFixed(1)}초`;
  $("alarm-more").hidden = !S.alarmQueue;
  $("alarm-more").textContent = `그 사이 경보 ${S.alarmQueue}건이 더 있어요 → 오른쪽 '경보 기록'에서 확인`;
  if (!dlg.open) dlg.showModal();
  beep();
}
$("alarm-ok").addEventListener("click", () => $("alarm").close());
$("help").addEventListener("click", () => $("guide").showModal());
$("guide-close").addEventListener("click", () => $("guide").close());

function unlockAudio() {
  try { S.ac = S.ac || new (window.AudioContext || window.webkitAudioContext)(); S.ac.resume(); } catch (_) {}
}
function beep() {
  if (!S.sound || !S.ac) return;
  const t = S.ac.currentTime;
  for (let i = 0; i < 3; i++) {
    const o = S.ac.createOscillator(), g = S.ac.createGain();
    o.frequency.value = 880; o.connect(g); g.connect(S.ac.destination);
    g.gain.setValueAtTime(0.0001, t + i * 0.28);
    g.gain.exponentialRampToValueAtTime(0.25, t + i * 0.28 + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.28 + 0.18);
    o.start(t + i * 0.28); o.stop(t + i * 0.28 + 0.2);
  }
}
$("sound").addEventListener("click", () => {
  S.sound = !S.sound; unlockAudio();
  $("sound").textContent = S.sound ? "🔔" : "🔕";
  toast(S.sound ? "🔔 경보 소리를 켰어요" : "🔕 경보 소리를 껐어요", "info");
});

/* ── 값 해석: 서버 경보 기준(계약 5절)과 같은 임계값 ─────────────── */
function imuMax(data) {
  let m = 0;
  for (const r of data.samples || []) m = Math.max(m, Math.hypot(r[0], r[1], r[2]));
  return m;
}
function metric(type, data) {
  if (!data) return null;
  return { env: data.temperature, co2: data.co2, occupancy: data.count, power: data.power,
    imu: data.samples ? imuMax(data) : null, vent: data.power, door: data.state === "open" ? 1 : 0 }[type] ?? null;
}

/* 기기 하나 → 타일에 보일 내용 */
function view(d) {
  const x = d.data;
  let v = { level: "ok", state: "정상", val: '<span class="s">수신 대기 중…</span>', gauge: null, limit: undefined, foot: d.last_seen ? ago(d.last_seen) : "기다리는 중" };
  if (x) switch (d.type) {
    case "env": {
      const t = x.temperature;
      v = Object.assign(v, t >= 30 ? { level: "bad", state: "너무 더워요!" } : t >= 27 ? { level: "warn", state: "조금 더워요" }
        : t < 16 ? { level: "warn", state: "추워요" } : { state: "쾌적해요" });
      v.val = `${t.toFixed(1)}<span class="u">°C</span><span class="s">습도 ${Math.round(x.humidity)}%</span>`;
      v.gauge = { min: 10, max: 40, value: t, mark: 30, label: "30°C" }; v.limit = 30; break;
    }
    case "co2": {
      const c = x.co2;
      v = Object.assign(v, c >= 2500 ? { level: "bad", state: "환기 필요!" } : c >= 1500 ? { level: "warn", state: "조금 답답해요" } : { state: "공기 좋아요" });
      v.val = `${Math.round(c)}<span class="u">ppm</span>`;
      v.gauge = { min: 0, max: 3500, value: c, mark: 2500, label: "2500" }; v.limit = 2500; break;
    }
    case "occupancy": {
      const n = x.count, cap = x.capacity;
      v = Object.assign(v, n > cap ? { level: "bad", state: "정원 초과!" } : n >= cap * 0.8 ? { level: "warn", state: "거의 꽉 찼어요" } : { state: "여유 있어요" });
      v.val = `${n}<span class="u">명</span><span class="s">/ ${cap}명</span>`;
      v.gauge = { min: 0, max: Math.max(cap * 1.3, n), value: n, mark: cap, label: `정원 ${cap}` }; v.limit = cap; break;
    }
    case "power": {
      const p = x.power;
      v = Object.assign(v, p >= 600 ? { level: "bad", state: "과부하!" } : p >= 450 ? { level: "warn", state: "많이 쓰는 중" } : { state: "정상 사용" });
      v.val = `${Math.round(p)}<span class="u">W</span>`;
      v.gauge = { min: 0, max: 1000, value: p, mark: 600, label: "600W" }; v.limit = 600; break;
    }
    case "imu": {
      const g = imuMax(x);
      v = Object.assign(v, g >= 2.5 ? { level: "bad", state: "넘어짐 감지!" } : g >= 1.6 ? { level: "warn", state: "흔들림" } : { state: "평소대로" });
      v.val = `${g.toFixed(2)}<span class="u">g</span><span class="s">가장 큰 충격</span>`;
      v.gauge = { min: 0, max: 4, value: g, mark: 2.5, label: "2.5g" }; v.limit = 2.5; break;
    }
    case "door": {
      const open = x.state === "open";
      const secs = open && d.last_seen ? Math.max(0, (now() - d.last_seen) / 1000) : 0;   // 문은 바뀔 때만 보고 → 마지막 수신 = 열린 시각
      v = Object.assign(v, !open ? { state: "닫혀 있어요" } : secs >= 120 ? { level: "bad", state: "너무 오래 열림!" } : { level: "warn", state: "열려 있어요" });
      v.val = open ? "열림" : "닫힘";
      v.open = open;
      if (open) v.gauge = { min: 0, max: 150, value: secs, mark: 120, label: "120초" };
      v.foot = open ? `열린 지 ${Math.floor(secs)}초` : "열고 닫을 때만 보고";
      break;
    }
    case "vent": {
      const on = x.state === "on";
      v.state = on ? "돌아가는 중" : "꺼져 있어요";
      v.val = `<span class="fan sm ${on ? "spin" : ""}">🌀</span> ${on ? "켜짐" : "꺼짐"}<span class="s">${Math.round(x.power)}W</span>`;
      v.on = on;
      v.rule = "관리자만 켜고 끌 수 있어요";
      break;
    }
  }
  if (v.gauge && !v.rule) v.rule = `경보 기준 ${v.gauge.label}`;
  v.short = d.type === "door" ? (x && x.state === "open" ? v.foot : "변화 시 보고")
    : d.last_seen ? ago(d.last_seen) : "";
  if (d.status === "offline") {
    v.level = "off";
    v.state = d.offline_at ? `연결 끊김 · ${Math.floor((Date.now() - d.offline_at) / 1000)}초째`
      : d.last_seen ? `연결 끊김 · ${ago(d.last_seen)} 마지막 수신` : "연결 끊김";
  } else if (d.status === "stale" && v.level !== "bad") {
    v.level = "warn";
    v.state = d.last_seen ? `소식 없음 · ${Math.floor((now() - d.last_seen) / 1000)}초째` : "소식 없음";
  }
  return v;
}

/* ── 렌더링 ──────────────────────────────────────────────────── */
function render() {
  if (!S.token) return;
  renderTop(); renderSummary(); renderRooms(); renderAlerts();
}

function renderTop() {
  $("clock").textContent = hms(now());
  $("live").className = `live ${S.live ? "on" : "off"}`;
  const a = S.lastEventAt ? ((Date.now() - S.lastEventAt) / 1000).toFixed(1) : "-";
  const p = latencyP95();
  $("live-text").textContent = S.live
    ? `실시간 연결됨 · 지연 ${p === null ? "-" : (p / 1000).toFixed(2) + "초"} · ${a}초 전 수신`
    : "실시간 끊김 · 다시 연결 중";
}

function latencyP95() {
  if (!S.latencies.length) return null;
  const a = [...S.latencies].sort((x, y) => x - y);
  return a[Math.floor(0.95 * (a.length - 1))];
}

function renderSummary() {
  const devs = [...S.devices.values()];
  const c = { online: 0, stale: 0, offline: 0 };
  devs.forEach((d) => { c[d.status] = (c[d.status] || 0) + 1; });
  const recent = S.alerts.find((a) => now() - a.created_at < 120000);
  const last = S.alerts[0];
  const tile = (cls, ico, lab, val, exp) =>
    `<div class="sum ${cls}"><div class="ico">${ico}</div><div><div class="lab">${lab}</div><div class="val">${val}</div><div class="exp">${exp}</div></div></div>`;
  const html = [
    tile("ok", "✅", "정상 작동", `${c.online}<small>/ ${devs.length}대</small>`, "데이터가 잘 들어오는 기기"),
    tile(c.stale ? "warn" : "", "⏳", "소식 없음", `${c.stale}<small>대</small>`, "연결은 됐는데 30초 넘게 조용함"),
    tile(c.offline ? "off" : "", "🔌", "연결 끊김", `${c.offline}<small>대</small>`, "기기가 네트워크에서 떨어짐"),
    tile(recent ? "bad" : "", "🚨", "경보", `${alertTotal()}<small>건</small>`,
      last ? `최근: ${hms(last.created_at)} ${ALERT_KO[last.type] || last.type}` : "아직 경보 없음"),
  ].join("");
  if ($("summary").innerHTML !== html) $("summary").innerHTML = html;
}

function set(t, key, html) {
  if (t.cache[key] !== html) { t.parts[key].innerHTML = html; t.cache[key] = html; }
}

function buildLayout(rooms) {
  $("rooms").innerHTML = "";
  S.tiles.clear(); S.roomEls.clear();
  $("rooms").style.setProperty("--rows", Math.max(1, rooms.length));
  for (const [room, devs] of rooms) {
    const art = document.createElement("article");
    art.className = "room";
    art.innerHTML = `<div class="room-head"><span class="room-name"></span><span class="room-flag"></span><span class="room-count">기기 ${devs.length}대</span></div><div class="tiles"></div>`;
    const tiles = art.querySelector(".tiles");
    tiles.style.setProperty("--n", devs.length);
    devs.forEach((d) => {
      const el = document.createElement("div");
      el.className = "tile";
      el.dataset.detail = d.device_id;
      el.innerHTML = `${d.type === "door" ? "" : '<canvas class="t-bg"></canvas>'}<div class="t-head"></div><div class="t-gauge"></div><div class="t-val"></div><div class="t-rule"></div>
        ${d.type === "vent" ? '<div class="t-ctl"></div>' : ""}<div class="t-foot"></div>`;
      const q = (s) => el.querySelector(s);
      S.tiles.set(d.device_id, { el, cls: "", cache: {}, canvas: q(".t-spark"), bg: q(".t-bg"),
        parts: { head: q(".t-head"), val: q(".t-val"), rule: q(".t-rule"), gauge: q(".t-gauge"), ctl: q(".t-ctl"), foot: q(".t-foot") } });
      tiles.appendChild(el);
    });
    S.roomEls.set(room, { art, name: art.querySelector(".room-name"), flag: art.querySelector(".room-flag"), cache: {} });
    $("rooms").appendChild(art);
  }
}

function renderRooms() {
  const map = new Map();
  for (const d of S.devices.values()) { if (!map.has(d.room)) map.set(d.room, []); map.get(d.room).push(d); }
  const rooms = [...map.entries()].sort((a, b) => a[0].localeCompare(b[0]))
    .map(([r, ds]) => [r, ds.sort((a, b) => TYPE_ORDER.indexOf(a.type) - TYPE_ORDER.indexOf(b.type) || a.device_id.localeCompare(b.device_id))]);
  const sig = rooms.map(([r, ds]) => r + ":" + ds.map((d) => d.device_id).join(",")).join("|");
  if (sig !== S.layoutSig) { S.layoutSig = sig; buildLayout(rooms); }
  if (!rooms.length) { $("rooms").innerHTML = `<div class="empty" style="grid-column:1/-1">기기 데이터를 기다리는 중이에요…</div>`; S.layoutSig = ""; return; }

  for (const [room, devs] of rooms) {
    let alarm = false, warnN = 0;
    for (const d of devs) {
      const t = S.tiles.get(d.device_id); if (!t) continue;
      const v = view(d);
      if (v.level === "bad") alarm = true;
      if (v.level === "warn" && d.status !== "stale") warnN += 1;
      const cls = `tile ${v.level}${t.parts.ctl ? " has-ctl" : ""}`;   // 버튼이 있는 칸(환기장치)은 안내 띠를 띄우지 않는다
      const susCls = (d.suspect || []).length && v.level !== "bad" && v.level !== "off" ? " suspect" : "";
      if (t.cls !== cls + susCls) { t.el.className = cls + susCls; t.cls = cls + susCls; }
      t.el.style.setProperty("--heat", heat(v).toFixed(2));
      const sus = (d.suspect || []).map((k) => SUSPECT_KO[k]).filter(Boolean);
      set(t, "head", `<span class="t-name"><span class="emo">${TYPE_EMO[d.type] || "📟"}</span>${TYPE_KO[d.type] || d.type}</span>
        ${sus.length && v.level !== "bad" && v.level !== "off"
          ? `<span class="t-sus" title="계약 경보는 아니지만 확인이 필요한 증상">${sus.join(" · ")}</span>`
          : `<span class="t-state ${v.level}">${esc(v.state)}</span>`}`);
      set(t, "val", v.val);
      const h = heat(v);
      // 정상인데 기준에 다가가는 중 = 노랑 (범례 "기준 가까움"), 주의·위험은 기존 주황→빨강
      t.parts.val.style.color = v.level === "off" || h === 0 ? ""
        : v.level === "ok" ? "#ca8a04"
        : `hsl(${Math.round(40 * (1 - h))}, ${Math.round(45 + 40 * h)}%, ${Math.round(42 - 4 * h)}%)`;
      set(t, "rule", esc(v.rule || ""));
      set(t, "gauge", picture(d, v));
      set(t, "foot", `<span class="id">${esc(d.device_id)}</span>
        <span class="st-pill ${esc(d.status)}">${esc((d.status || "").toUpperCase())}${v.short ? " · " + esc(v.short) : ""}</span>
        <span class="zoom" title="눌러서 최근 10분 그래프 보기">📈<b>그래프</b></span>`);
      if (t.parts.ctl) set(t, "ctl", ventControls(d));
      if (t.canvas) drawSpark(t.canvas, S.series.get(d.device_id) || [], v);
      if (t.bg) drawSpark(t.bg, S.series.get(d.device_id) || [], v);          // 칸 배경에 실시간 그래프
      // 테두리 전체를 위험도 색으로 (평소엔 회색 얇게 → 기준에 가까울수록 굵고 진하게)
      // 주의 · 위험은 CSS 가 칸 전체 테두리를 굵게 칠한다. 정상인데 기준에 다가가는 중일 때만 여기서 서서히 물들인다
      const border = v.level !== "ok" || susCls ? "" : h > 0 ? "#eab308" : "";
      t.el.style.borderColor = border;
      t.el.style.borderWidth = border ? `${2 + Math.round(2 * h)}px` : "";
    }
    const r = S.roomEls.get(room);
    if (r) {
      const nm = `${esc(roomLabel(room))}${roomLabel(room) !== room ? `<small>${esc(room)}</small>` : ""}`;
      if (r.cache.name !== nm) { r.name.innerHTML = nm; r.cache.name = nm; }
      // 방 상태도 칸 · 요약과 같은 색 말투로: 경보(빨강) > 끊김(검정) > 소식 없음(주황) > 이상 없음
      const offN = devs.filter((d) => d.status === "offline").length;
      const staleN = devs.filter((d) => d.status === "stale").length;
      const flag = alarm ? `<span class="room-flag bad">🚨 경보 중</span>`
        : offN ? `<span class="room-flag off">🔌 끊김 ${offN}대</span>`
        : staleN ? `<span class="room-flag check long">⏳ 소식없음 ${staleN}대</span>`
        : warnN ? `<span class="room-flag check">⚠️ 주의 ${warnN}대</span>` : `<span class="room-flag ok">✅ 이상 없음</span>`;
      if (r.cache.flag !== flag) { r.flag.outerHTML = flag; r.flag = r.art.querySelector(".room-flag"); r.cache.flag = flag; }
      const ac = `room${alarm ? " is-alarm" : ""}`;   // "alarm" 은 경보 팝업 이름이라 겹치지 않게
      if (r.art.className !== ac) r.art.className = ac;
    }
  }
}

/* 칸 가운데 그림: 숫자 센서는 반원 게이지(빨간 구간 = 경보 기준 이상), 문 · 환기장치는 움직이는 그림 */
function picture(d, v) {
  if (d.type === "vent") return "";
  if (d.type === "door" && !v.gauge) return `<div class="pic"><span class="door ${v.open ? "open" : ""}">🚪</span></div>`;
  if (!v.gauge) return `<div class="pic"><span>${TYPE_EMO[d.type] || "📟"}</span></div>`;
  const g = v.gauge, pct = (val) => Math.max(0, Math.min(100, ((val - g.min) / (g.max - g.min)) * 100));
  const p = pct(g.value), m = pct(g.mark);
  // 기준에 가까워질수록 채도 · 명도를 올린다: 평소엔 무채색, 기준 근처에서 주황, 넘으면 선명한 빨강
  const t = heat(v);
  // 범례와 같은 신호등 색: 평소 = 초록, 기준에 다가가면 주황 → 넘으면 빨강
  const col = v.level === "off" ? "#cbd5e1" : t === 0 ? "#16a34a" : v.level === "ok" ? "#eab308"
    : `hsl(${Math.round(38 * (1 - t))}, ${Math.round(80 + 10 * t)}%, ${Math.round(48 - 2 * t)}%)`;
  const arc = "M8,50 A42,42 0 0 1 92,50";
  return `<svg class="dial" viewBox="0 0 100 56" aria-hidden="true">
    <path d="${arc}" pathLength="100" class="track"/>
    <path d="${arc}" pathLength="100" class="zone" stroke-dasharray="${(100 - m).toFixed(1)} 100" stroke-dashoffset="${(-m).toFixed(1)}"/>
    <path d="${arc}" pathLength="100" class="fill" stroke="${col}" stroke-dasharray="${p.toFixed(1)} 100"/>
    <text x="50" y="50" class="dial-ico" style="filter:grayscale(${(1 - t).toFixed(2)}) brightness(${(0.9 + 0.2 * t).toFixed(2)})">${TYPE_EMO[d.type] || ""}</text></svg>`;
}

/* 0 = 기준과 멀다(무채색) ~ 1 = 기준 도달 이상(가장 선명) */
function heat(v) {
  if (!v.gauge || v.level === "off") return 0;
  const g = v.gauge, r = (g.value - g.min) / ((g.mark - g.min) || 1);
  return Math.max(0, Math.min(1, (r - 0.75) / 0.25));   // 기준의 75% 까지는 무채색
}

function ventControls(d) {
  // viewer 에게도 버튼은 보여 준다 — 누르면 실제로 서버에 요청하고, 서버가 403 으로 거절하는 것을 팝업으로 보여 준다
  if (S.role !== "manager") return `<div class="vent-btns">
    <button class="btn locked" data-cmd="on" data-did="${esc(d.device_id)}" title="관리자만 조작할 수 있어요">켜기</button>
    <button class="btn locked" data-cmd="off" data-did="${esc(d.device_id)}" title="관리자만 조작할 수 있어요">끄기</button>
    <button class="btn graph-btn" title="최근 10분 그래프">📈</button></div>`;
  if (S.pending.has(d.device_id)) return `<div class="vent-btns"><button class="btn" disabled style="grid-column:1/-1">⏳ 명령 보내는 중…</button></div>`;
  const st = d.data?.state;
  return `<div class="vent-btns">
    <button class="btn ${st === "on" ? "on-now" : ""}" data-cmd="on" data-did="${esc(d.device_id)}">켜기</button>
    <button class="btn ${st === "off" ? "off-now" : ""}" data-cmd="off" data-did="${esc(d.device_id)}">끄기</button>
    <button class="btn graph-btn" title="최근 10분 그래프">📈</button></div>`;
}

function drawSpark(c, arr, v) {
  const dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth || 160, h = c.clientHeight || 26;
  if (!w || !h) return;
  if (c.width !== w * dpr) { c.width = w * dpr; c.height = h * dpr; }
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  if (arr.length < 2) return;
  const t1 = now(), t0 = t1 - HISTORY_MS;
  let lo = Infinity, hi = -Infinity;
  for (const [, y] of arr) { lo = Math.min(lo, y); hi = Math.max(hi, y); }
  if (v.limit !== undefined) { lo = Math.min(lo, v.limit); hi = Math.max(hi, v.limit); }
  if (hi - lo < 1e-6) { lo -= 1; hi += 1; }
  const X = (t) => ((t - t0) / (t1 - t0)) * (w - 4) + 2, Y = (y) => h - 3 - ((y - lo) / (hi - lo)) * (h - 6);
  if (v.limit !== undefined) {
    g.strokeStyle = "rgba(220,38,38,.5)"; g.setLineDash([3, 3]); g.lineWidth = 1;
    g.beginPath(); g.moveTo(0, Y(v.limit)); g.lineTo(w, Y(v.limit)); g.stroke(); g.setLineDash([]);
  }
  const col = v.level === "bad" ? "#ffffff" : v.level === "warn" ? "#d97706" : v.level === "off" ? "#94a3b8" : "#16a34a";   // 위험 칸은 빨간 바탕이라 흰 선
  g.beginPath(); arr.forEach(([t, y], i) => (i ? g.lineTo(X(t), Y(y)) : g.moveTo(X(t), Y(y))));
  g.strokeStyle = col; g.lineWidth = 2.5; g.stroke();
  const [lt, ly] = arr[arr.length - 1];
  g.fillStyle = col; g.beginPath(); g.arc(X(lt), Y(ly), 3, 0, 7); g.fill();
}

/* ── 옆 패널 (탭) ─────────────────────────────────────────────── */
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
  S.tab = b.dataset.tab;
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
  $("tab-alerts").hidden = S.tab !== "alerts"; $("tab-quality").hidden = S.tab !== "quality"; $("tab-cmds").hidden = S.tab !== "cmds";
}));

function alertActive(a) {
  // 같은 기기의 가장 최근 경보이고, 지금 값이 아직 경보 기준을 넘고 있으면 "진행 중"
  const latest = S.alerts.find((x) => x.device_id === a.device_id && x.type === a.type);
  const d = S.devices.get(a.device_id);
  return latest === a && !!d && d.type === ALERT_KIND[a.type] && view(d).level === "bad";
}

function alertTotal() { return Math.max(S.alertTotal || 0, S.alerts.length); }

function renderAlerts() {
  $("alert-count").textContent = alertTotal();
  const html = S.alerts.length ? S.alerts.slice(0, 50).map((a) => {
    const on = alertActive(a);
    return `<li class="alert ${S.newAlerts.has(a.alert_id) ? "new" : ""} ${on ? "" : "done"}">
      <div class="li-top"><span class="li-title">${esc(ALERT_TITLE[a.type] || a.type)}</span>
        <span class="a-state ${on ? "on" : ""}">${on ? "🔴 진행 중" : "⚪ 끝남"}</span></div>
      <div class="li-msg"><b>${esc(roomLabel(a.room))}</b> · ${esc(a.message)}</div>
      <div class="a-grid">
        <span>기준</span><b>${esc(ALERT_RULE[a.type] || "-")}</b>
        <span>구간 시작</span><b>${hms(a.started_at)}</b>
        <span>경보 발생</span><b>${hms(a.created_at)} (탐지 ${((a.created_at - a.started_at) / 1000).toFixed(1)}초)</b>
      </div>
      <div class="li-meta">${esc(a.device_id)} · ${esc(a.alert_id)}</div></li>`;
  }).join("") : `<li class="empty">아직 경보가 없어요 😊<br><small>위험한 값이 들어오면 여기에 쌓여요</small></li>`;
  if (S.alertsHtml !== html || S.newAlerts.size) { $("tab-alerts").innerHTML = html; S.alertsHtml = html; }
  S.newAlerts.clear();
}

function renderQuality() {
  const s = S.stats; if (!s) return;
  const rs = s.invalid_by_reason || {}, mx = Math.max(1, ...Object.values(rs));
  const p95 = latencyP95();
  const up = s.uptime_s || 0;
  $("tab-quality").innerHTML = `
    <div class="q-flow">
      <div class="q-box"><div class="k">📥 받은 메시지</div><div class="v">${(s.received || 0).toLocaleString()}</div></div>
      <div class="q-box ok"><div class="k">💾 저장한 메시지</div><div class="v">${(s.stored || 0).toLocaleString()}</div></div>
      <div class="q-box warn"><div class="k">🔁 중복이라 버림</div><div class="v">${(s.duplicate || 0).toLocaleString()}</div></div>
      <div class="q-box warn"><div class="k">🧹 고장난 메시지 버림</div><div class="v">${(s.invalid || 0).toLocaleString()}</div></div>
    </div>
    ${Object.keys(REASON_KO).map((k) => `<div class="q-row"><span>${REASON_KO[k]}</span>
      <span class="tr"><i style="width:${((rs[k] || 0) / mx * 100).toFixed(0)}%"></i></span><span class="n">${rs[k] || 0}</span></div>`).join("")}
    <div class="q-note">💡 브로커(우체국)는 메시지를 검사하지 않아요. 이 앱이 <b>깨진 메시지 · 범위 밖 값 · 같은 번호(seq)의 중복</b>을 골라내서
      저장 · 경보 · 화면에 쓰지 않습니다.</div>
    <div class="q-sys">
      <span>📡 MQTT ${s.mqtt_connected ? "✅ 연결됨" : "❌ 끊김"}</span><span>🔄 접속 ${s.mqtt_connects}회</span><span>♻️ 기기 재시작 감지 ${s.seq_resets || 0}회</span>
      <span>⏱️ 화면 지연 ${p95 === null ? "-" : (p95 / 1000).toFixed(2) + "초"}</span><span>🖥️ 화면 ${s.sse_clients}개</span>
      <span>📦 대기 ${s.queue_depth}</span><span>⏳ 가동 ${Math.floor(up / 3600)}시간 ${Math.floor(up / 60) % 60}분</span>
    </div>`;
}

function renderCmds() {
  const log = (S.stats?.cmd_log || []).slice().reverse();
  const label = { acked: "✅ 응답 받음", state_confirmed: "👀 상태로 확인", failed: "❌ 실패" };
  $("tab-cmds").innerHTML = log.length ? log.slice(0, 20).map((c) => `<li>
    <div class="li-top"><span class="li-title">🌀 ${esc(c.device_id)} ${c.action === "on" ? "켜기" : "끄기"}</span>
      <span class="res ${esc(c.result)}">${label[c.result] || esc(c.result)}</span></div>
    <div class="li-meta">${hms(c.at)} · ${(c.elapsed_ms / 1000).toFixed(1)}초 걸림 · 결과 상태 ${esc(c.state ?? "-")} · ${esc(c.cmd_id)}</div></li>`).join("")
    : `<li class="empty">아직 보낸 명령이 없어요</li>`;
}

/* ── 환기 제어 · 상세 ─────────────────────────────────────────── */
function showDenied(did, action) {
  $("deny-meta").textContent = `POST /api/v1/devices/${did}/commands  {"action": "${action}"}  →  403 Forbidden`;
  $("deny").showModal();
}
$("deny-ok").addEventListener("click", () => $("deny").close());

function toast(msg, kind = "") {
  const t = $("toast"); t.textContent = msg; t.className = `toast ${kind}`; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, 4500);
}
const newKey = () => (crypto.randomUUID && crypto.randomUUID()) || `k-${Date.now()}-${Math.random().toString(16).slice(2)}`;

$("rooms").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button[data-cmd]");
  if (btn) {
    ev.stopPropagation();
    const did = btn.dataset.did, action = btn.dataset.cmd, word = action === "on" ? "켜기" : "끄기";
    S.pending.add(did); render();
    if (S.role === "manager") toast(`⏳ 환기장치 ${word} 명령을 보내는 중…`, "info");
    const t0 = performance.now();
    try {
      const r = await api(`/devices/${encodeURIComponent(did)}/commands`, { method: "POST",
        headers: { "Idempotency-Key": newKey() }, body: JSON.stringify({ action }) });
      const sec = ((performance.now() - t0) / 1000).toFixed(1);
      if (r.result === "acked") toast(`✅ 환기장치 ${word} 성공! (응답 ${sec}초)`, "ok");
      else if (r.result === "state_confirmed") toast(`👀 응답은 없었지만 실제로 ${r.state === "on" ? "켜진" : "꺼진"} 것을 확인했어요 (${sec}초)`, "info");
      else toast(`❌ 환기장치 ${word} 실패 — 기기가 응답하지 않아요`, "bad");
    } catch (e) {
      if (e.status === 403) showDenied(did, action);
      else toast(`❌ 명령 실패: ${e.message}`, "bad");
    } finally {
      S.pending.delete(did); render(); refreshStats();
    }
    return;
  }
  const tile = ev.target.closest("[data-detail]");
  if (tile) openDetail(tile.dataset.detail);
});

async function openDetail(did) {
  const d = S.devices.get(did); if (!d) return;
  $("detail-title").textContent = `${TYPE_EMO[d.type] || ""} ${TYPE_KO[d.type] || d.type} — ${roomLabel(d.room)}`;
  $("detail-sub").textContent = `${did} · 최근 10분 기록 · 빨간 점선 = 경보 기준 · 빨간 세로선 = 경보가 시작된 시각`;
  $("detail-rows").innerHTML = `<tr><td colspan="4">불러오는 중…</td></tr>`;
  $("detail").showModal();
  const from = Math.floor(now() - 10 * 60 * 1000);
  let items = [];
  try { items = (await api(`/readings?device_id=${encodeURIComponent(did)}&from=${from}&limit=10000`)).items; } catch (_) {}
  drawDetail($("detail-chart"), items.map((it) => [it.received_at, metric(d.type, it.data)]).filter((x) => x[1] !== null), view(d), from,
    S.alerts.filter((a) => a.device_id === did && a.started_at >= from));
  $("detail-rows").innerHTML = items.slice(-12).reverse().map((it) => {
    const v = view(Object.assign({}, d, { data: it.data, status: "online" }));
    return `<tr><td>${it.seq}</td><td>${hms(it.received_at)}</td><td>${((it.received_at - it.ts) / 1000).toFixed(2)}초</td>
      <td>${v.val.replace(/<[^>]+>/g, " ")}</td></tr>`;
  }).join("") || `<tr><td colspan="4">최근 10분 데이터가 없어요</td></tr>`;
}
$("detail-close").addEventListener("click", () => $("detail").close());

function drawDetail(c, arr, v, t0, alerts = []) {
  const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
  c.width = w * dpr; c.height = h * dpr;
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const L = 56, R = 14, T = 18, B = 28, t1 = now();
  g.font = "13px sans-serif";
  if (arr.length < 2) { g.fillStyle = "#8a96a3"; g.fillText("표시할 데이터가 없어요", L, h / 2); return; }
  let lo = Infinity, hi = -Infinity;
  for (const [, y] of arr) { lo = Math.min(lo, y); hi = Math.max(hi, y); }
  if (v.limit !== undefined) { lo = Math.min(lo, v.limit); hi = Math.max(hi, v.limit); }
  const pad = (hi - lo) * 0.12 || 1; lo -= pad; hi += pad;
  const X = (t) => L + ((t - t0) / (t1 - t0)) * (w - L - R), Y = (y) => T + (1 - (y - lo) / (hi - lo)) * (h - T - B);
  g.strokeStyle = "#e3e8ee"; g.fillStyle = "#8a96a3"; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = lo + ((hi - lo) * i) / 4;
    g.beginPath(); g.moveTo(L, Y(y)); g.lineTo(w - R, Y(y)); g.stroke();
    g.fillText(y.toFixed(Math.abs(hi) < 10 ? 2 : 0), 8, Y(y) + 4);
  }
  for (let i = 0; i <= 5; i++) { const t = t0 + ((t1 - t0) * i) / 5; g.fillText(hms(t).slice(0, 5), X(t) - 18, h - 8); }
  if (v.limit !== undefined) {
    g.strokeStyle = "#dc2626"; g.setLineDash([6, 4]); g.lineWidth = 1.5;
    g.beginPath(); g.moveTo(L, Y(v.limit)); g.lineTo(w - R, Y(v.limit)); g.stroke(); g.setLineDash([]);
    g.fillStyle = "#dc2626"; g.fillText(`경보 기준 ${v.limit}`, w - R - 100, Y(v.limit) - 6);
  }
  for (const a of alerts) {
    g.strokeStyle = "rgba(220,38,38,.75)"; g.lineWidth = 2;
    g.beginPath(); g.moveTo(X(a.started_at), T); g.lineTo(X(a.started_at), h - B); g.stroke();
    g.fillStyle = "#dc2626"; g.fillText(`🚨 ${hms(a.created_at)}`, X(a.started_at) + 4, T + 12);
  }
  g.beginPath(); arr.forEach(([t, y], i) => (i ? g.lineTo(X(t), Y(y)) : g.moveTo(X(t), Y(y))));
  g.strokeStyle = "#2563eb"; g.lineWidth = 2.5; g.stroke();
}

/* 새로고침해도 로그인 유지 */
(function init() {
  const t = sget("token");
  if (t) { S.token = t; boot(); }
  renderAlerts();
})();
