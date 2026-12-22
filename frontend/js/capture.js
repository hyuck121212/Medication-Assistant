// 약봉투 촬영 → 자르기·회전 → 읽기 → 사진과 나란히 확인 → 등록
import { h, icon, api, toast, busy, confirmBox, SLOT, SLOTS, today, addDays, koDate, speakButton } from "./lib.js";
import { go } from "./app.js";
import { sync } from "./remind.js";

let shot = null; // {canvas, result} 이 화면을 떠나거나 등록을 마치면 버린다. 사진은 기기에도 서버에도 저장하지 않는다.
const MAX = 2400;

// ── 사진 고르기와 다듬기 ─────────────────────────────────
export function capture() {
  shot = null;
  const root = h("div");
  const picker = (label, main, extra) => h("label.btn" + (main ? ".main" : ""), {}, main && icon("camera"), label,
    h("input.file", { type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, ...extra, onchange: async e => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      try { editor(root, await load(f)); } catch { toast("사진을 열 수 없습니다. 다른 사진을 골라 주세요.", true); }
    } }));
  root.append(
    h("div.stack", {}, picker("사진 찍기", true, { capture: "environment" }), picker("앨범에서 고르기"), h("a.btn.quiet", { href: "#/write" }, "직접 입력하기")),
    h("h2", {}, "잘 읽히게 찍는 방법"),
    h("div.note", {}, h("p", {}, "1. 봉투를 펴서 밝은 곳에 놓아 주세요."), h("p", {}, "2. 약 이름과 숫자가 화면에 꽉 차게 찍어 주세요."), h("p", {}, "3. 그림자와 빛 반사를 피해 주세요.")),
    h("p.sub", {}, "사진은 글자를 읽는 데만 쓰고 저장하지 않습니다. 읽은 내용은 직접 확인한 뒤에만 등록됩니다."));
  root.querySelectorAll("label.btn").forEach(l => { l.tabIndex = 0; l.addEventListener("keydown", e => ["Enter", " "].includes(e.key) && (e.preventDefault(), l.querySelector("input").click())); });
  return root;
}

async function load(file) {
  const b = await createImageBitmap(file, { imageOrientation: "from-image" }), s = Math.min(1, MAX / Math.max(b.width, b.height));
  const c = h("canvas", { width: Math.round(b.width * s), height: Math.round(b.height * s) });
  c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
  b.close();
  return c;
}

function rotated(src, dir) {
  const c = h("canvas", { width: src.height, height: src.width }), g = c.getContext("2d");
  g.translate(c.width / 2, c.height / 2);
  g.rotate(dir * Math.PI / 2);
  g.drawImage(src, -src.width / 2, -src.height / 2);
  return c;
}

export function cut(src, x, y, w, hh, max = MAX) {
  const s = Math.min(1, max / Math.max(w, hh)), c = h("canvas", { width: Math.max(1, Math.round(w * s)), height: Math.max(1, Math.round(hh * s)) });
  c.getContext("2d").drawImage(src, x, y, w, hh, 0, 0, c.width, c.height);
  return c;
}

function editor(root, src) {
  let box = { l: 0.02, t: 0.02, r: 0.98, b: 0.98 };
  const view = h("canvas"), frame = h("div.frame"), wrap = h("div.editor", {}, view, frame);
  const NAMES = { lt: "왼쪽 위", rt: "오른쪽 위", lb: "왼쪽 아래", rb: "오른쪽 아래" };
  const handles = Object.keys(NAMES).map(k => h("button.handle", { type: "button", "data-k": k, "aria-label": `${NAMES[k]} 모서리. 화살표 키로 옮길 수 있습니다` }));
  wrap.append(...handles);
  const paint = () => {
    const pc = v => `${v * 100}%`;
    Object.assign(frame.style, { left: pc(box.l), top: pc(box.t), width: pc(box.r - box.l), height: pc(box.b - box.t) });
    handles.forEach(e => { const [x, y] = e.dataset.k; Object.assign(e.style, { left: pc(box[x]), top: pc(box[y]) }); });
  };
  const show = () => {
    const w = Math.min(root.clientWidth || 340, 448), s = Math.min(w / src.width, innerHeight * 0.5 / src.height);
    view.width = src.width * s * devicePixelRatio;
    view.height = src.height * s * devicePixelRatio;
    Object.assign(view.style, { width: src.width * s + "px", height: src.height * s + "px" });
    view.getContext("2d").drawImage(src, 0, 0, view.width, view.height);
    paint();
  };
  const move = (k, dx, dy) => {
    const lim = (v, a, b) => Math.min(b, Math.max(a, v)), min = 0.12;
    if (k === "all") {
      dx = lim(dx, -box.l, 1 - box.r); dy = lim(dy, -box.t, 1 - box.b);
      box = { l: box.l + dx, r: box.r + dx, t: box.t + dy, b: box.b + dy };
    } else {
      if (k[0] === "l") box.l = lim(box.l + dx, 0, box.r - min); else box.r = lim(box.r + dx, box.l + min, 1);
      if (k[1] === "t") box.t = lim(box.t + dy, 0, box.b - min); else box.b = lim(box.b + dy, box.t + min, 1);
    }
    paint();
  };
  for (const el of [frame, ...handles]) {
    el.addEventListener("pointerdown", e => {
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      let x = e.clientX, y = e.clientY;
      const on = m => { const r = view.getBoundingClientRect(); move(el.dataset.k || "all", (m.clientX - x) / r.width, (m.clientY - y) / r.height); x = m.clientX; y = m.clientY; };
      const off = () => { el.removeEventListener("pointermove", on); };
      el.addEventListener("pointermove", on);
      el.addEventListener("pointerup", off, { once: true });
      el.addEventListener("pointercancel", off, { once: true });
    });
    el.addEventListener("keydown", e => {
      const d = { ArrowLeft: [-0.02, 0], ArrowRight: [0.02, 0], ArrowUp: [0, -0.02], ArrowDown: [0, 0.02] }[e.key];
      if (d) { e.preventDefault(); move(el.dataset.k || "all", ...d); }
    });
  }
  const turn = d => { src = rotated(src, d); box = { l: 0.02, t: 0.02, r: 0.98, b: 0.98 }; show(); };
  root.replaceChildren(h("p", {}, h("strong", {}, "약 이름과 숫자가 테두리 안에 들어오게 맞춰 주세요.")), wrap,
    h("div.stack", {}, h("div.pair", {}, h("button.btn.quiet", { type: "button", onclick: () => turn(-1) }, "↺ 왼쪽으로"), h("button.btn.quiet", { type: "button", onclick: () => turn(1) }, "오른쪽으로 ↻")),
      h("button.btn.main", { type: "button", onclick: () => read(root, src, cut(src, box.l * src.width, box.t * src.height, (box.r - box.l) * src.width, (box.b - box.t) * src.height)) }, "약봉투 읽기"),
      h("button.btn.quiet", { type: "button", onclick: () => go("capture") }, "사진 다시 고르기")));
  show();
}

async function read(root, src, canvas) {
  const stop = new AbortController();
  root.replaceChildren(h("div.busy", { role: "status" }, h("div.spin"), "약봉투의 글자를 읽고 있습니다", h("p.sub", {}, "보통 몇 초 걸립니다."), h("button.btn.small.quiet", { type: "button", onclick: () => stop.abort() }, "그만두기")));
  try {
    const form = new FormData();
    form.append("image", await new Promise(r => canvas.toBlob(r, "image/jpeg", 0.93)), "bag.jpg");
    const result = await api("/ocr", { method: "POST", form, signal: stop.signal });
    if (!root.isConnected) return;
    shot = { canvas, result };
    go("check");
  } catch (e) {
    if (!root.isConnected) return;
    editor(root, src);
    if (e.name !== "AbortError") root.prepend(h("p.error", { role: "alert" }, e.message));
  }
}

// ── 약 하나를 확인하는 칸 ─────────────────────────────────
const UNITS = ["정", "캡슐", "포", "mL", "방울", "회", "g"];
const blank = () => ({ name: "", times: null, days: null, amount: null, unit: null, slots: [], meal: null, memo: "", item_code: null, source: "manual", f: {} });

function fromOcr(m, common) {
  const pickf = k => (m[k]?.value == null && common[k]?.value != null ? { ...common[k], status: "check", reason: "봉투에 한 번만 적힌 값이에요" } : m[k] || { status: "missing", value: null });
  const f = { name: m.name || { status: "missing", value: null }, times: pickf("times"), days: pickf("days"), amount: m.amount || { status: "missing", value: null } };
  return { ...blank(), name: f.name.value || "", times: f.times.value ?? null, days: f.days.value ?? null, amount: f.amount.value ?? null, unit: m.unit || null, source: "ocr", f };
}

/** 등록할 약 한 칸. 흐리게 읽힌 값은 사용자가 고치거나 '사진과 같아요'를 눌러야 확인된 것으로 본다. */
function medForm(m, { canvas, single, changed = () => {}, remove, spread } = {}) {
  const open = new Set(Object.entries(m.f).filter(([, v]) => v.status !== "ok").map(([k]) => k)); // 아직 확인하지 않은 항목
  let sure = false, noAmount = !!m.id && m.amount == null;
  const root = h("section.card", {}), title = h("h3", {}, m.name || "새 약");
  const okBtn = h("button.btn.main", { type: "button", "aria-pressed": "false", onclick: () => {
    const p = problem();
    err.textContent = p ? p[1] : "";
    if (p) { parts[p[0]]?.scrollIntoView({ block: "center", behavior: "smooth" }); return; }
    setSure(!sure);
  } });
  const err = h("p.error", { role: "alert" }), parts = {};
  const setSure = v => { sure = v; root.classList.toggle("done", v); okBtn.setAttribute("aria-pressed", String(v)); okBtn.textContent = v ? "✓ 확인했습니다 (다시 누르면 취소)" : canvas ? "약봉투와 같아요" : "내용이 맞아요"; okBtn.classList.toggle("main", !v); changed(); };
  const touch = k => { if (k) { open.delete(k); states[k]?.(); } err.textContent = ""; if (sure) setSure(false); };
  const states = {};
  const stateOf = k => {
    const el = h("div");
    states[k] = () => {
      const f = m.f[k];
      el.replaceChildren(...(!f || !open.has(k) ? [] : f.status === "missing"
        ? [h("p.state.missing", {}, k === "amount" ? "1회 복용량을 찾지 못했어요. 약봉투를 보고 넣어 주세요." : "사진에서 찾지 못했어요. 약봉투를 보고 넣어 주세요.")]
        : [h("div.state.check", {}, `${f.reason || "흐리게 읽혔어요"}. 사진과 같은지 봐 주세요.`, h("button.btn.small", { type: "button", onclick: () => { open.delete(k); states[k](); err.textContent = ""; } }, "사진과 같아요"))]));
    };
    states[k]();
    return el;
  };
  function problem() {
    if (!m.name.trim()) return ["name", "약 이름을 넣어 주세요."];
    if (open.has("name")) return ["name", "약 이름이 사진과 같은지 확인해 주세요."];
    if (!m.times) return ["times", "하루에 몇 번 먹는지 넣어 주세요."];
    if (open.has("times")) return ["times", "하루 횟수가 사진과 같은지 확인해 주세요."];
    if (m.times > 4) return ["times", "하루 4회까지 등록할 수 있습니다. 복용법은 약봉투를 따라 주세요."];
    if (!m.days) return ["days", "며칠분인지 넣어 주세요."];
    if (open.has("days")) return ["days", "복용 기간이 사진과 같은지 확인해 주세요."];
    if (m.amount == null && !noAmount) return ["amount", "1회 복용량을 넣거나 ‘적혀 있지 않아요’를 눌러 주세요."];
    if (m.amount != null && open.has("amount")) return ["amount", "1회 복용량이 사진과 같은지 확인해 주세요."];
    if (m.slots.length !== m.times) return ["slots", `하루 ${m.times}회이니 먹는 시간을 ${m.times}개 골라 주세요.`];
    return null;
  }

  // 이름과 공식 목록 후보
  const nameIn = h("input.input", { value: m.name, maxlength: "100", autocomplete: "off", "aria-label": "약 이름" }), cands = h("div.cands");
  const showCands = list => cands.replaceChildren(...(list.length ? [h("p.crop-label", {}, "공식 의약품 목록에서 비슷한 이름입니다. 약봉투와 똑같은 것이 있을 때만 고르세요."),
    ...list.slice(0, 4).map(c => h("button.cand", { type: "button", "aria-pressed": String(c.name === m.name), onclick: () => { nameIn.value = m.name = c.name; m.item_code = c.item_code; title.textContent = c.name; touch("name"); cands.replaceChildren(); } }, c.name, h("small", {}, [c.company, c.form].filter(Boolean).join(" · "))))] : []));
  let wait;
  nameIn.addEventListener("input", () => {
    m.name = nameIn.value; m.item_code = null; title.textContent = m.name || "새 약"; touch("name");
    clearTimeout(wait);
    wait = setTimeout(async () => { const q = m.name; if (q.trim().length < 2) return showCands([]); const r = await api("/drugs?q=" + encodeURIComponent(q)).catch(() => null); if (r && q === m.name) showCands(r.items); }, 350);
  });
  const c0 = m.f.name?.candidates || [];
  if (m.f.name && m.f.name.status !== "ok") showCands(c0); else if (c0[0]?.score >= 0.97) m.item_code = c0[0].item_code;

  const stepper = (k, label, unit, max) => {
    const i = h("input.input", { type: "number", inputmode: "numeric", min: "1", max: String(max), value: m[k] ?? "", "aria-label": label });
    const set = v => { m[k] = v === "" ? null : Number.isInteger(+v) && +v >= 1 && +v <= max ? +v : null; touch(k); if (k === "times") drawSlots(); };
    const bump = d => { const v = Math.min(max, Math.max(1, (m[k] || 0) + d)); i.value = v; set(v); };
    i.addEventListener("input", () => set(i.value));
    return parts[k] = h("div.part", {}, h("span.label", {}, `${label} (${unit})`), h("div.step", {}, h("button", { type: "button", "aria-label": label + " 줄이기", onclick: () => bump(-1) }, "−"), i, h("button", { type: "button", "aria-label": label + " 늘리기", onclick: () => bump(1) }, "+")), stateOf(k));
  };
  const amt = h("input.input", { type: "number", inputmode: "decimal", min: "0", step: "any", value: m.amount ?? "", "aria-label": "1회 복용량" });
  const units = m.unit && !UNITS.includes(m.unit) ? [m.unit, ...UNITS] : UNITS;
  const unit = h("select.input", { "aria-label": "단위", onchange: e => { m.unit = e.target.value || null; touch(); } }, h("option", { value: "" }, "단위"), units.map(u => h("option", { value: u, selected: u === m.unit }, u)));
  const none = h("button.chip", { type: "button", "aria-pressed": String(noAmount), onclick: () => { noAmount = !noAmount; if (noAmount) { amt.value = ""; m.amount = null; m.unit = null; unit.value = ""; } none.setAttribute("aria-pressed", String(noAmount)); touch("amount"); } }, "적혀 있지 않아요");
  amt.addEventListener("input", () => { m.amount = +amt.value > 0 ? +amt.value : null; noAmount = false; none.setAttribute("aria-pressed", "false"); touch("amount"); });

  const slotBox = h("div");
  const chip = (label, on, fn) => h("button.chip", { type: "button", "aria-pressed": String(on), onclick: fn }, label);
  function drawSlots() {
    const n = m.times, set = s => { m.slots = SLOTS.filter(x => s.includes(x)); touch(); drawSlots(); };
    if (n && m.slots.length > n) m.slots = [];
    slotBox.replaceChildren(h("fieldset.chips", {}, h("legend", {}, n ? `언제 드시나요? (${m.slots.length}/${Math.min(n, 4)}개 고름)` : "언제 드시나요?"), SLOTS.map(s => chip(SLOT[s], m.slots.includes(s), () => set(m.slots.includes(s) ? m.slots.filter(x => x !== s) : [...m.slots, s])))),
      ...(n === 3 && !m.slots.length ? [h("button.btn.small", { type: "button", onclick: () => set(["morning", "lunch", "evening"]) }, "아침·점심·저녁으로 고르기")] : []),
      ...(spread && n && m.slots.length === n ? [h("button.btn.small.quiet", { type: "button", onclick: () => spread(m) }, `하루 ${n}회인 다른 약도 같은 시간으로`)] : []));
  }
  const mealBox = h("fieldset.chips"), drawMeal = () => mealBox.replaceChildren(h("legend", {}, "식전·식후 (적혀 있을 때만)"), ...[["before", "식전"], ["after", "식후"]].map(([v, l]) => chip(l, m.meal === v, () => { m.meal = m.meal === v ? null : v; touch(); drawMeal(); })));
  drawSlots();
  drawMeal();
  parts.name = h("div.part", {}, h("span.label", {}, "약 이름"), nameIn, stateOf("name"), cands);
  parts.amount = h("div.part", {}, h("span.label", {}, "1회 복용량"), h("div.pair", {}, amt, unit), h("div.chips", {}, none), stateOf("amount"));
  parts.slots = h("div.part", {}, slotBox);
  root.append(...[h("div.row", {}, title, remove && h("button.btn.small.quiet", { type: "button", onclick: remove }, "빼기")), canvas && photo(canvas, m.f),
    parts.name, stepper("times", "하루 횟수", "회", 9), stepper("days", "복용 기간", "일분", 365), parts.amount, parts.slots, h("div.part", {}, mealBox),
    h("label.field", {}, h("span", {}, "메모 (선택)"), h("input.input", { value: m.memo || "", maxlength: "200", placeholder: "예: 흰색 둥근 약", oninput: e => { m.memo = e.target.value; touch(); } })), err, !single && okBtn].filter(Boolean));
  setSure(false);
  return { el: root, m, problem, get sure() { return sure; }, slots: s => { m.slots = [...s]; touch(); drawSlots(); }, fail: t => { err.textContent = t; setSure(false); root.scrollIntoView({ block: "start" }); }, note: t => (err.textContent = t), parts };
}

/** 이 약이 적힌 줄을 원본 사진에서 잘라 보여 준다. 줄이 길면 이름과 숫자를 나눠 글자를 키운다. */
function photo(canvas, f) {
  const k = canvas.width / shot.result.image.width, b = f.name?.box, pad = (b ? Math.hypot(b[3][0] - b[0][0], b[3][1] - b[0][1]) : 30) * 0.7;
  const area = keys => {
    const pts = keys.flatMap(x => f[x]?.box || []);
    if (!pts.length) return null;
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]), x = Math.max(0, Math.min(...xs) - pad) * k, y = Math.max(0, Math.min(...ys) - pad) * k;
    return [x, y, Math.min(canvas.width - x, (Math.max(...xs) + pad) * k - x), Math.min(canvas.height - y, (Math.max(...ys) + pad) * k - y)];
  };
  const image = (a, label) => { const c = cut(canvas, ...a, 1400); c.className = "crop"; c.setAttribute("role", "img"); c.setAttribute("aria-label", label); return c; };
  const all = area(["name", "times", "days", "amount"]);
  if (!all) return null;
  const name = area(["name"]), nums = area(["times", "days", "amount"]);
  return h("div", {}, h("p.crop-label", {}, "약봉투 사진"), all[2] / all[3] > 5 && name && nums ? [image(name, "약봉투에 적힌 약 이름"), image(nums, "약봉투에 적힌 숫자")] : image(all, "약봉투에서 이 약이 적힌 부분"));
}

/** 첫 복용 날짜와 시간대. 처음에는 아무것도 고르지 않은 상태로 둔다. */
function startPicker(slotsNow, changed) {
  const v = { date: null, slot: null, other: false }, root = h("section.card");
  const draw = () => {
    const t = today(), use = SLOTS.filter(s => slotsNow().includes(s)), chip = (l, on, fn) => h("button.chip", { type: "button", "aria-pressed": String(on), onclick: () => { fn(); changed(); draw(); } }, l);
    if (v.slot && !use.includes(v.slot)) v.slot = null;
    root.replaceChildren(h("h3", {}, "첫 약은 언제 드시나요?"),
      h("div.chips", {}, chip("오늘", v.date === t && !v.other, () => { v.date = t; v.other = false; }), chip("내일", v.date === addDays(t, 1) && !v.other, () => { v.date = addDays(t, 1); v.other = false; }), chip("다른 날", v.other, () => { v.other = true; v.date = v.date || t; })),
      ...(v.other ? [h("input.input", { type: "date", value: v.date, "aria-label": "시작 날짜", onchange: e => { v.date = e.target.value || null; changed(); } })] : []),
      use.length ? h("fieldset.chips", {}, h("legend", {}, "그날 처음 먹는 시간"), use.map(s => chip(SLOT[s], v.slot === s, () => { v.slot = s; }))) : h("p.sub", {}, "위에서 약 먹는 시간을 먼저 골라 주세요."));
  };
  draw();
  return { el: root, v, draw };
}

/** 약마다 먹는 시간대가 다르므로, 고른 시간 이후 그 약의 첫 시간대를 찾는다. */
export function firstDose(slots, date, slot) {
  const s = SLOTS.filter(x => slots.includes(x)), n = s.find(x => SLOTS.indexOf(x) >= SLOTS.indexOf(slot));
  return n ? { start_date: date, start_slot: n } : { start_date: addDays(date, 1), start_slot: s[0] };
}

const body = (m, start) => ({ name: m.name.trim(), amount: m.amount, unit: m.unit, times: m.times, days: m.days, slots: m.slots, meal: m.meal, memo: m.memo, item_code: m.item_code, source: m.source, confirmed: true, ...start });

function register(models, canvas) {
  let forms = [];
  const list = h("div"), err = h("p.error", { role: "alert" }), btn = h("button.btn.main", { type: "button" });
  const refresh = () => { const n = forms.filter(f => f.sure).length; btn.textContent = forms.length > 1 ? `약 ${forms.length}개 등록하기 (확인 ${n}/${forms.length})` : "등록하기"; err.textContent = ""; };
  const start = startPicker(() => forms.flatMap(f => f.m.slots), refresh);
  const add = m => {
    const f = medForm(m, {
      canvas: canvas && m.source === "ocr" && canvas, changed: () => { refresh(); start.draw(); },
      remove: async () => { if (forms.length > 1 ? await confirmBox("이 약을 뺄까요?", `${m.name || "이 약"}은 등록하지 않습니다.`, "빼기") : true) { forms = forms.filter(x => x !== f); f.el.remove(); if (!forms.length) add(blank()); refresh(); start.draw(); } },
      spread: from => { forms.filter(x => x.m !== from && x.m.times === from.times).forEach(x => x.slots(from.slots)); toast("같은 횟수의 약에 똑같이 적용했습니다."); },
    });
    forms.push(f);
    list.append(f.el);
    refresh();
  };
  models.forEach(add);
  btn.addEventListener("click", () => busy(btn, async () => {
    const bad = forms.find(f => !f.sure);
    if (bad) { const p = bad.problem(); bad.note(p ? p[1] : "약봉투와 비교한 뒤 확인 단추를 눌러 주세요."); (p ? bad.parts[p[0]] : bad.el.lastElementChild).scrollIntoView({ block: "center" }); return; }
    if (!start.v.date || !start.v.slot) { err.textContent = "첫 약을 드실 날짜와 시간을 골라 주세요."; start.el.scrollIntoView({ block: "center" }); return; }
    try {
      const r = await api("/medications", { method: "POST", body: { items: forms.map(f => body(f.m, firstDose(f.m.slots, start.v.date, start.v.slot))) } });
      shot = null;
      toast(`약 ${r.ids.length}개를 등록했습니다.`);
      sync().catch(() => {});
      go(start.v.date > today() ? "meds" : "today");
    } catch (e) { if (e.index !== undefined && forms[e.index]) forms[e.index].fail(e.message); else err.textContent = e.message; }
  }));
  return [list, h("button.btn.quiet", { type: "button", onclick: () => { add(blank()); forms.at(-1).el.scrollIntoView(); } }, "+ 약 더 넣기"), h("h2", {}, "시작하는 때"), start.el, err, btn];
}

export function check() {
  if (!shot) { queueMicrotask(() => go("capture")); return h("div"); }
  const { canvas, result: r } = shot, full = cut(canvas, 0, 0, canvas.width, canvas.height, 1200);
  full.className = "crop";
  full.classList.add("full");
  const models = r.medications.length ? r.medications.map(m => fromOcr(m, r.common)) : [fromOcr({}, r.common)];
  const say = () => models.map(m => `${m.name || "이름을 읽지 못한 약"}. ${m.times ? `하루 ${m.times}회` : "횟수를 읽지 못함"}. ${m.days ? `${m.days}일분` : "기간을 읽지 못함"}`).join(". ") + ". 약봉투와 비교해 주세요.";
  return [h("p", {}, h("strong", {}, r.medications.length ? `약 ${r.medications.length}개를 읽었습니다. 사진과 같은지 하나씩 확인해 주세요.` : "약 이름을 찾지 못했습니다. 다시 찍거나 직접 넣어 주세요.")),
    h("p.note.warn", {}, r.blurry ? "사진이 흐립니다. 잘못 읽은 곳이 많을 수 있으니 되도록 다시 찍어 주세요." : "컴퓨터가 잘못 읽을 수 있습니다. 약봉투의 이름과 숫자를 기준으로 고쳐 주세요."),
    h("div.row", {}, speakButton(say), h("a.btn.small.quiet", { href: "#/capture" }, "다시 찍기")),
    h("details", { open: !r.medications.length }, h("summary.check", {}, "사진 전체 보기"), full), ...register(models, canvas)];
}

export const write = () => [h("p", {}, "약봉투를 보고 그대로 넣어 주세요."), ...register([blank()])];

export async function edit(q) {
  const m = await api("/medications/" + Number(q.get("id"))), err = h("p.error", { role: "alert" });
  const f = medForm({ ...blank(), ...m, memo: m.memo || "" }, { single: true });
  let slot = m.start_slot;
  return [f.el, h("p.note", {}, `시작: ${koDate(m.start_date)} ${SLOT[slot]}. 오늘 이후의 일정만 바뀌고 지난 기록은 그대로 남습니다.`), err, h("button.btn.main", {
    type: "button", onclick: e => busy(e.currentTarget, async () => {
      const p = f.problem();
      if (p) { f.note(p[1]); f.parts[p[0]].scrollIntoView({ block: "center" }); return; }
      try {
        await api("/medications/" + m.id, { method: "PUT", body: body(f.m, f.m.slots.includes(slot) ? { start_date: m.start_date, start_slot: slot } : firstDose(f.m.slots, m.start_date, slot)) });
        toast("수정했습니다."); sync().catch(() => {}); go("meds");
      } catch (x) { err.textContent = x.message; }
    }),
  }, "약봉투와 같게 고쳤어요. 저장")];
}
