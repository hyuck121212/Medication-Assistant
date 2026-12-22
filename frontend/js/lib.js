// 화면 도우미: 요소 만들기, 서버 호출, 읽어 주기, 저장된 화면 설정
export const SLOT = { morning: "아침", lunch: "점심", evening: "저녁", bedtime: "자기 전" };
export const SLOTS = Object.keys(SLOT);
export const bridge = window.AndroidBridge;

/** 글자는 항상 textContent로 넣는다. 서버나 OCR에서 온 글이 태그로 해석되지 않는다. */
export function h(tag, props = {}, ...kids) {
  const [name, ...cls] = tag.split(".");
  const el = document.createElement(name || "div");
  if (cls.length) el.className = cls.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "list" && k !== "type" && typeof v !== "string") el[k] = v;
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false));
  return el;
}

const PATHS = {
  camera: '<path d="M10 24h14l5-8h22l5 8h14a4 4 0 0 1 4 4v34a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V28a4 4 0 0 1 4-4z" fill="#fff"/><circle cx="40" cy="44" r="13" fill="#c2cdff"/><circle cx="40" cy="44" r="6" fill="#5271ff"/>',
  bag: '<path d="M18 14h44v56H18z" fill="#fff"/><path d="M18 14h44v14H18z" fill="#5271ff"/><path d="M26 40h28M26 50h28M26 60h16"/>',
  pill: '<g transform="rotate(-40 40 40)"><path d="M40 26h16a14 14 0 0 1 0 28H40z" fill="#fff"/><path d="M40 26H24a14 14 0 0 0 0 28h16z" fill="#5271ff"/><rect x="10" y="26" width="60" height="28" rx="14" fill="none"/><path d="M40 26v28"/></g>',
  calendar: '<rect x="12" y="16" width="56" height="52" rx="6" fill="#fff"/><path d="M12 22a6 6 0 0 1 6-6h44a6 6 0 0 1 6 6v10H12z" fill="#5271ff"/><path d="M26 10v12M54 10v12M24 46l6 6 10-12M48 46h10M48 56h10"/>',
  list: '<rect x="14" y="10" width="52" height="60" rx="6" fill="#fff"/><path d="M36 28h20M36 42h20M36 56h20"/><circle cx="26" cy="28" r="4" fill="#5271ff"/><circle cx="26" cy="42" r="4" fill="#5271ff"/><circle cx="26" cy="56" r="4" fill="#5271ff"/>',
  chat: '<path d="M12 18h56v36H38L24 66V54H12z" fill="#fff" stroke="#fff"/><circle cx="28" cy="36" r="4" fill="#2f4bd1" stroke="none"/><circle cx="40" cy="36" r="4" fill="#2f4bd1" stroke="none"/><circle cx="52" cy="36" r="4" fill="#2f4bd1" stroke="none"/>',
};
export function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 80 80", fill: "none", stroke: "#1d2a6b", "stroke-width": 4, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) s.setAttribute(k, v);
  s.innerHTML = PATHS[name]; // 위에 적어 둔 고정 그림만 쓴다
  return s;
}

export class ApiError extends Error {
  constructor(message, status, field, index) { super(message); Object.assign(this, { status, field, index }); }
}
export async function api(path, { method = "GET", body, form, signal } = {}) {
  let r;
  try {
    r = await fetch("/api" + path, { method, signal, credentials: "same-origin", headers: body ? { "Content-Type": "application/json" } : {}, body: form || (body ? JSON.stringify(body) : undefined) });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("서버에 연결하지 못했습니다. 인터넷 연결을 확인하고 다시 눌러 주세요.", 0);
  }
  const d = await r.json().catch(() => ({}));
  if (r.ok) return d;
  if (r.status === 401 && !path.startsWith("/auth/") && path !== "/me") location.hash = "#/login";
  throw new ApiError(d.error || "요청을 처리하지 못했습니다.", r.status, d.field, d.index);
}

let timer;
export function toast(msg, bad = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = bad ? "on bad" : "on";
  clearTimeout(timer);
  timer = setTimeout(() => (t.className = ""), bad ? 5000 : 3000);
}

/** 누르는 동안 단추를 잠가 두 번 저장되지 않게 한다. */
export async function busy(btn, fn) {
  if (btn.disabled) return;
  btn.disabled = true;
  try { return await fn(); } catch (e) { if (e.name !== "AbortError") toast(e.message, true); } finally { btn.disabled = false; }
}

export function confirmBox(title, text, yes, no = "취소", bad = false) {
  return new Promise(done => {
    const d = h("dialog", { "aria-labelledby": "dlg" }, h("h2", { id: "dlg" }, title), h("p", {}, text),
      h("div.stack", {}, h(bad ? "button.btn.bad" : "button.btn.main", { type: "button", onclick: () => d.close("yes") }, yes), h("button.btn.quiet", { type: "button", onclick: () => d.close() }, no)));
    d.addEventListener("close", () => { d.remove(); done(d.returnValue === "yes"); });
    document.body.append(d);
    d.showModal();
  });
}

export const pad = n => String(n).padStart(2, "0");
/** 기기 시간대와 관계없이 한국 날짜를 쓴다. */
export const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
export const addDays = (d, n) => new Date(Date.parse(d + "T00:00:00Z") + n * 864e5).toISOString().slice(0, 10);
export const koDate = (d, week = true) => {
  const t = new Date(d + "T00:00:00Z");
  return `${t.getUTCMonth() + 1}월 ${t.getUTCDate()}일` + (week ? ` ${"일월화수목금토"[t.getUTCDay()]}요일` : "");
};
export const koTime = t => { const [a, b] = t.split(":").map(Number); return `${a < 12 ? "오전" : "오후"} ${(a + 11) % 12 + 1}시${b ? ` ${b}분` : ""}`; };
export const amount = m => m.amount == null ? "1회량은 약봉투 확인" : `1회 ${m.amount}${m.unit || ""}`;
export const meal = m => ({ before: "식전", after: "식후" })[m.meal] || "";

const voice = () => window.speechSynthesis?.getVoices().find(v => v.lang.startsWith("ko") && v.localService) || window.speechSynthesis?.getVoices().find(v => v.lang.startsWith("ko"));
export const canSpeak = () => !!(bridge?.speak || window.speechSynthesis);
export function speak(text) {
  if (bridge?.speak) return bridge.speak(text);
  if (!window.speechSynthesis) return toast("이 기기에서는 읽어 주기를 쓸 수 없습니다.", true);
  speechSynthesis.cancel();
  const u = Object.assign(new SpeechSynthesisUtterance(text), { lang: "ko-KR", rate: 0.9 });
  if (voice()) u.voice = voice();
  speechSynthesis.speak(u);
}
export function hush() { bridge?.hush ? bridge.hush() : window.speechSynthesis?.cancel(); }
export const speakButton = text => canSpeak() && h("button.btn.small.quiet", { type: "button", onclick: () => speak(typeof text === "function" ? text() : text) }, "🔊 읽어 주기");

export const prefs = {
  get size() { return localStorage.getItem("size") || "1"; },
  get contrast() { return localStorage.getItem("contrast") || "normal"; },
  set(k, v) { localStorage.setItem(k, v); this.apply(); },
  apply() { document.documentElement.dataset.size = this.size; document.documentElement.dataset.contrast = this.contrast; },
};
