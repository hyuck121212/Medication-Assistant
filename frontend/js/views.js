import { h, icon, api, toast, busy, confirmBox, SLOT, SLOTS, today, addDays, koDate, koTime, amount, meal, speakButton, prefs, pad, bridge } from "./lib.js";
import { go, redraw } from "./app.js";
import { sync, askPermission } from "./remind.js";

const digits = v => v.replace(/\D/g, "");
const phoneFormat = e => { const d = digits(e.target.value).slice(0, 11); e.target.value = d.length > 7 ? `${d.slice(0, 3)}-${d.slice(3, d.length - 4)}-${d.slice(-4)}` : d.length > 3 ? `${d.slice(0, 3)}-${d.slice(3)}` : d; };

function field(label, props, hint) {
  const input = h("input.input", props);
  return h("label.field", {}, h("span", {}, label), input, hint && h("span.sub", {}, hint));
}

function form(fields, label, submit) {
  const err = h("p.error", { role: "alert" });
  const btn = h("button.btn.main", { type: "submit" }, label);
  return h("form.formbox", {
    novalidate: true, onsubmit: async e => {
      e.preventDefault();
      err.textContent = "";
      const f = e.target;
      f.querySelectorAll("[aria-invalid]").forEach(i => i.removeAttribute("aria-invalid"));
      btn.disabled = true;
      try { await submit(Object.fromEntries(new FormData(f)), f); } catch (x) {
        err.textContent = x.message;
        const bad = x.field && f.elements[x.field];
        if (bad) { bad.setAttribute("aria-invalid", "true"); bad.focus(); }
      } finally { btn.disabled = false; }
    },
  }, fields, err, btn);
}

export function login(_, state) {
  return [
    form([
      field("전화번호", { name: "phone", type: "tel", inputmode: "numeric", autocomplete: "username", placeholder: "010-0000-0000", oninput: phoneFormat }),
      field("비밀번호 (숫자 6자리)", { name: "pin", type: "password", inputmode: "numeric", autocomplete: "current-password", maxlength: "6" }),
    ], "로그인", async d => { state.me = await api("/auth/login", { method: "POST", body: d }); go("home"); sync().catch(() => {}); }),
    h("h2", {}, "처음이신가요?"), h("a.btn", { href: "#/signup" }, "회원가입"),
  ];
}

export function signup(_, state) {
  return form([
    field("이름", { name: "name", autocomplete: "name", maxlength: "20" }),
    field("전화번호", { name: "phone", type: "tel", inputmode: "numeric", autocomplete: "username", placeholder: "010-0000-0000", oninput: phoneFormat }),
    field("비밀번호 (숫자 6자리)", { name: "pin", type: "password", inputmode: "numeric", autocomplete: "new-password", maxlength: "6" }, "생일이나 전화번호는 피해 주세요."),
    field("보호자 전화번호 (선택)", { name: "guardian_phone", type: "tel", inputmode: "numeric", autocomplete: "off", placeholder: "없으면 비워 두세요", oninput: phoneFormat }, "적어 두기만 하고, 알림은 설정에서 따로 켜야 시작됩니다."),
    h("p.note", {}, "이름, 전화번호, 복약 기록은 이 서버에만 저장합니다. 약봉투 사진은 읽은 뒤 저장하지 않습니다. 설정에서 언제든 모두 지울 수 있습니다."),
    h("label.check", {}, h("input", { type: "checkbox", name: "agree" }), "위 내용에 동의합니다"),
  ], "가입하고 시작하기", async d => { state.me = await api("/auth/signup", { method: "POST", body: { ...d, agree: d.agree === "on" } }); go("home"); });
}

// ── 첫 화면 ───────────────────────────────────────────
export async function home(_, state) {
  const day = await api("/today");
  const next = day.slots.find(s => s.doses.some(d => d.status !== "done"));
  const names = s => s.doses.filter(d => !d.taken_at).map(d => d.name);
  const card = !day.total ? h("section.next.calm", {}, h("p.big", {}, "오늘은 등록된 약이 없습니다"), h("p", {}, "약봉투를 찍으면 약을 등록할 수 있습니다."))
    : !next ? h("section.next.calm", {}, h("p.big", {}, "오늘 약을 모두 기록했습니다"), h("p", {}, `${day.total}번 중 ${day.done}번 완료`))
      : h("section.next", {}, h("p", {}, `오늘 ${day.total}번 중 ${day.done}번 완료`), h("p.big", {}, `${next.label} 약 · ${koTime(next.time)}`),
        h("p", {}, names(next).slice(0, 2).join(", ") + (names(next).length > 2 ? ` 외 ${names(next).length - 2}개` : "")), h("a.btn", { href: "#/today" }, "약 확인하고 기록하기"));
  const tile = (to, ic, t) => h("a.tile", { href: "#/" + to }, icon(ic), t);
  return [h("p.hello", {}, `${state.me.name} 님, ${koDate(day.date)}입니다`), card,
    h("nav.grid", { "aria-label": "주요 메뉴" }, tile("capture", "camera", "약봉투 찍기"), tile("history", "list", "복약 내역"), tile("today", "pill", "오늘의 약"), tile("month", "calendar", "이달의 약")),
    h("div.foot", {}, h("div.links", {}, h("a.link", { href: "#/meds" }, "내 약 목록"), h("a.link", { href: "#/settings" }, "글자·알림 설정")), h("a.fab", { href: "#/chat" }, icon("chat"), "챗봇"))];
}

// ── 오늘의 약 ──────────────────────────────────────────
const tag = d => h("span.tag." + d.status, {}, d.status === "done" ? `✓ ${d.taken_at.slice(11, 16)} 기록` : d.status === "none" ? "기록 없음" : "예정");

export async function todayView(q) {
  const date = q.get("date") || today(), now = today(), root = h("div");
  const draw = day => {
    const set = (btn, body, msg) => busy(btn, async () => {
      const r = await api("/doses/complete", { method: "POST", body: { date, ...body } });
      draw(r.day);
      toast(msg);
      sync().catch(() => {});
    });
    const say = () => `${koDate(date)} 약입니다. ` + day.slots.map(s => `${s.label} ${koTime(s.time)}. ` + s.doses.map(d => `${d.name}, ${amount(d)}${d.taken_at ? ", 완료" : ""}`).join(". ")).join(". ");
    root.replaceChildren(
      h("div.daynav", {}, h("button", { type: "button", "aria-label": "전날", onclick: () => go("today?date=" + addDays(date, -1)) }, "‹"),
        h("strong", {}, koDate(date), h("br"), date === now ? "오늘" : h("a", { href: "#/today" }, "오늘로 가기")),
        h("button", { type: "button", "aria-label": "다음 날", onclick: () => go("today?date=" + addDays(date, 1)) }, "›")),
      ...(day.total ? [h("div.row", {}, h("p", {}, h("strong", {}, `${day.total}번 중 ${day.done}번 완료`)), speakButton(say))] : [
        h("div.empty", {}, icon("pill"), h("p", {}, "이날 먹을 약이 없습니다."), h("a.btn.main", { href: "#/capture" }, "약봉투 찍어 등록하기"))]),
      ...day.slots.map(s => h("section.card" + (s.done === s.total ? ".done" : ""), {},
        h("div.slot-head", {}, h("h3", {}, s.label), h("span", {}, koTime(s.time)), h("span.sub", {}, `${s.done}/${s.total}`)),
        date <= now && s.done < s.total && h("button.btn.main", { type: "button", onclick: e => set(e.currentTarget, { slot: s.slot, done: true }, `${s.label} 약을 완료로 기록했습니다.`) }, `${s.label} 약 모두 먹었어요`),
        s.doses.map(d => h("div.dose", {}, h("div", {}, h("b", {}, d.name), h("p.sub", {}, [amount(d), meal(d), d.memo].filter(Boolean).join(" · ")), tag(d)),
          date <= now && (d.taken_at
            ? h("button.btn.small.quiet", { type: "button", "aria-label": `${d.name} 기록 취소`, onclick: e => set(e.currentTarget, { ids: [d.id], done: false }, "기록을 취소했습니다.") }, "취소")
            : h("button.btn.small", { type: "button", "aria-label": `${d.name} 먹었어요`, onclick: e => set(e.currentTarget, { ids: [d.id], done: true }, "완료로 기록했습니다.") }, "먹었어요")))))),
      ...(day.slots.some(s => s.doses.some(d => d.status === "none")) ? [h("p.note", {}, "‘기록 없음’은 앱에 기록이 없다는 뜻입니다. 이미 드셨는지 확실하지 않으면 더 드시기 전에 약사에게 물어보세요.")] : []));
  };
  draw(await api("/today?date=" + encodeURIComponent(date)));
  return root;
}

// ── 복약 내역 ──────────────────────────────────────────
export async function history(q) {
  const to = q.get("to") || today(), from = q.get("from") || addDays(to, -6), t = today();
  const pre = (label, n) => h("button.chip", { type: "button", "aria-pressed": String(to === t && from === addDays(t, 1 - n)), onclick: () => go(`history?from=${addDays(t, 1 - n)}&to=${t}`) }, label);
  const head = [h("div.chips", {}, pre("최근 7일", 7), pre("한 달", 30), pre("석 달", 90)),
    h("form", { onsubmit: e => { e.preventDefault(); const f = e.target.elements; go(`history?from=${f.from.value}&to=${f.to.value}`); } },
      h("div.pair", {}, h("label.field", {}, h("span", {}, "시작"), h("input.input", { type: "date", name: "from", value: from, required: true })), h("label.field", {}, h("span", {}, "끝"), h("input.input", { type: "date", name: "to", value: to, required: true }))),
      h("button.btn", { type: "submit" }, "이 기간 보기"))];
  let r;
  try { r = await api(`/history?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`); } catch (e) {
    if (e.status !== 400) throw e;
    return [...head, h("p.error", { role: "alert" }, e.message)];
  }
  const sum = r.days.reduce((a, d) => [a[0] + d.done, a[1] + d.slots.flatMap(s => s.doses).filter(x => x.status !== "upcoming").length], [0, 0]);
  return [...head, h("h2", {}, `${koDate(from, false)} ~ ${koDate(to, false)}`),
    r.days.length ? h("p", {}, `예정 시간이 지났거나 기록한 ${sum[1]}번 중 `, h("strong", {}, `${sum[0]}번 완료`)) : h("div.empty", {}, icon("list"), h("p", {}, "이 기간에는 복약 일정이 없습니다.")),
    ...r.days.map(d => h("section.card", {}, h("div.row", {}, h("h3", {}, koDate(d.date)), h("a.btn.small.quiet", { href: "#/today?date=" + d.date, "aria-label": `${koDate(d.date)} 기록 고치기` }, "고치기")),
      d.slots.map(s => h("div.part", {}, h("strong", {}, s.label), s.doses.map(x => h("div.row", {}, h("span", {}, x.name), tag(x)))))))];
}

// ── 이달의 약 ──────────────────────────────────────────
const MARK = { all: ["○", "모두 완료"], some: ["△", "일부 완료"], none: ["－", "기록 없음"], upcoming: ["·", "예정"] };
export async function month(q) {
  const t = today(), [y, m] = (q.get("m") || t.slice(0, 7)).split("-").map(Number), r = await api(`/history/month?year=${y}&month=${m}`);
  const move = n => { const d = new Date(Date.UTC(y, m - 1 + n, 1)); go(`month?m=${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}`); };
  const first = new Date(Date.UTC(y, m - 1, 1)).getUTCDay(), last = new Date(Date.UTC(y, m, 0)).getUTCDate(), rows = [];
  for (let i = 0; i < first + last; i += 7) {
    rows.push(h("tr", {}, [0, 1, 2, 3, 4, 5, 6].map(k => {
      const n = i + k - first + 1;
      if (n < 1 || n > last) return h("td");
      const d = `${y}-${pad(m)}-${pad(n)}`, e = r.days[d], [sign, text] = e ? MARK[e.state] : ["", ""];
      return h("td", {}, h("button" + (d === t ? ".today" : ""), { type: "button", disabled: !e, "aria-label": `${n}일 ${e ? `${text}, ${e.total}번 중 ${e.done}번` : "일정 없음"}`, onclick: () => go("today?date=" + d) }, h("span" + (k ? "" : ".sun"), {}, n), h("span.mark." + (e?.state || "no"), {}, sign)));
    })));
  }
  return [h("div.daynav", {}, h("button", { type: "button", "aria-label": "이전 달", onclick: () => move(-1) }, "‹"), h("strong", {}, `${y}년 ${m}월`), h("button", { type: "button", "aria-label": "다음 달", onclick: () => move(1) }, "›")),
    h("table.cal", {}, h("thead", {}, h("tr", {}, [..."일월화수목금토"].map(d => h("th", { scope: "col" }, d)))), h("tbody", {}, rows)),
    h("ul.legend", {}, Object.entries(MARK).map(([k, [s, l]]) => h("li", {}, h("span.mark." + k, {}, s), " " + l))),
    Object.keys(r.days).length ? h("p.sub", {}, "날짜를 누르면 그날 기록을 볼 수 있습니다.") : h("p.note", {}, "이달에는 등록된 복약 일정이 없습니다.")];
}

// ── 내 약 목록 ─────────────────────────────────────────
export async function meds() {
  const { items } = await api("/medications"), STATE = { active: "복용 중", waiting: "시작 전", ended: "기간 끝남", stopped: "목록에서 뺌" };
  if (!items.length) return h("div.empty", {}, icon("bag"), h("p", {}, "아직 등록한 약이 없습니다."), h("a.btn.main", { href: "#/capture" }, "약봉투 찍어 등록하기"));
  const card = m => h("section.card", {}, h("div.row", {}, h("h3", {}, m.name), h("span.tag" + (m.state === "active" ? ".done" : ""), {}, STATE[m.state])),
    h("dl", {}, h("dt", {}, "복용"), h("dd", {}, `하루 ${m.times}회 · ${m.slots.map(s => SLOT[s]).join(", ")}${meal(m) ? " " + meal(m) : ""}`), h("dt", {}, "1회량"), h("dd", {}, m.amount == null ? "약봉투 확인" : `${m.amount}${m.unit || ""}`),
      h("dt", {}, "기간"), h("dd", {}, `${koDate(m.start_date, false)} ~ ${koDate(m.end_date, false)} (${m.days}일분)`), m.memo && [h("dt", {}, "메모"), h("dd", {}, m.memo)]),
    ["active", "waiting"].includes(m.state) && h("div.pair", {}, h("a.btn.small", { href: "#/edit?id=" + m.id }, "수정"), h("button.btn.small.bad", {
      type: "button", onclick: async e => {
        const b = e.currentTarget;
        if (await confirmBox("이 약을 목록에서 뺄까요?", `${m.name}의 남은 일정과 알림이 사라집니다. 지난 기록은 남습니다. 약을 그만 드셔도 되는지는 먼저 의사나 약사에게 확인하세요.`, "목록에서 빼기", "그대로 두기", true))
          busy(b, async () => { await api("/medications/" + m.id, { method: "DELETE" }); toast("목록에서 뺐습니다."); sync().catch(() => {}); redraw(); });
      },
    }, "목록에서 빼기")));
  const now = items.filter(m => ["active", "waiting"].includes(m.state)), old = items.filter(m => !now.includes(m));
  return [h("a.btn.main", { href: "#/capture" }, "약 추가하기"), now.length > 0 && [h("h2", {}, `지금 드시는 약 ${now.length}개`), now.map(card)], old.length > 0 && [h("h2", {}, "지난 약"), old.map(card)]].flat(3);
}

// ── 챗봇 ───────────────────────────────────────────────
export function chat() {
  const log = h("div.chat", { role: "log", "aria-live": "polite" }), sug = h("div.chips"), input = h("input.input", { name: "q", maxlength: "300", placeholder: "궁금한 점을 적어 주세요", "aria-label": "질문", autocomplete: "off" });
  const say = (text, cls = "", source) => { log.append(h("div.bubble" + cls, {}, text, source && h("small", {}, "출처: " + source))); log.lastChild.scrollIntoView({ block: "nearest" }); };
  const suggest = list => sug.replaceChildren(...list.map(s => h("button.chip", { type: "button", onclick: () => ask(s) }, s)));
  let waiting = false, last = "";
  async function ask(q) {
    q = q.trim();
    if (!q || waiting) return;
    waiting = true;
    say(q, ".me");
    input.value = "";
    try {
      const r = await api("/chat", { method: "POST", body: { message: q } });
      last = r.answer;
      say(r.answer, r.kind === "urgent" ? ".urgent" : "", r.source);
      suggest(r.suggestions);
    } catch (e) { say(e.message); } finally { waiting = false; }
  }
  say("등록한 약과 복용 기록을 찾아 드립니다. 약을 바꾸거나 끊는 문제, 몸이 불편한 증상은 답하지 않으니 약사나 의사에게 물어보세요.");
  suggest(["오늘 먹을 약 알려줘", "다음 약은 언제야?", "아침 약 먹었나?", "약이 며칠 남았어?"]);
  const SR = !bridge && (window.SpeechRecognition || window.webkitSpeechRecognition);
  const mic = SR && h("button.btn.small.quiet", {
    type: "button", onclick: async e => {
      const b = e.currentTarget;
      if (!localStorage.getItem("mic-ok") && !(await confirmBox("말로 물어볼까요?", "브라우저의 음성 인식을 씁니다. 브라우저에 따라 목소리가 브라우저 회사의 서버로 전송될 수 있습니다.", "말로 묻기", "글로 쓰기"))) return;
      localStorage.setItem("mic-ok", "1");
      const r = Object.assign(new SR(), { lang: "ko-KR" });
      b.disabled = true;
      r.onresult = x => { input.value = x.results[0][0].transcript; input.focus(); };
      r.onerror = () => toast("말을 알아듣지 못했습니다. 다시 눌러 주세요.", true);
      r.onend = () => (b.disabled = false);
      r.start();
    },
  }, "🎤 말하기");
  return [log, sug, h("div.row", {}, mic, speakButton(() => last || "아직 답변이 없습니다.")), h("form.ask", { onsubmit: e => { e.preventDefault(); ask(input.value); } }, input, h("button.btn.main.small", { type: "submit" }, "보내기"))];
}

// ── 설정 ───────────────────────────────────────────────
export async function settings(_, state) {
  state.me = await api("/me");
  const me = state.me, g = me.guardian, { items } = await api("/guardian/messages");
  const save = async (body, msg) => { state.me = await api("/me", { method: "PATCH", body }); toast(msg); sync().catch(() => {}); };
  const pick = (legend, list, cur, on) => h("fieldset.chips", {}, h("legend", {}, legend), list.map(([v, l]) => h("button.chip", { type: "button", "aria-pressed": String(v === cur), onclick: e => { on(v, e.currentTarget); } }, l)));
  const press = b => b.parentNode.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  const err = h("p.error", { role: "alert" }), gphone = h("input.input", { type: "tel", inputmode: "numeric", placeholder: g.phone || "010-0000-0000", "aria-label": "보호자 전화번호", autocomplete: "off", oninput: phoneFormat }),
    consent = h("input", { type: "checkbox" });
  let delay = g.delay;
  return [
    h("h2", {}, "화면"), pick("글자 크기", [["1", "보통"], ["2", "크게"], ["3", "아주 크게"]], prefs.size, (v, b) => { prefs.set("size", v); press(b); }),
    pick("색", [["normal", "기본"], ["high", "또렷하게"]], prefs.contrast, (v, b) => { prefs.set("contrast", v); press(b); }),
    h("h2", {}, "약 먹는 시간"),
    h("form", { onsubmit: e => { e.preventDefault(); busy(e.submitter, () => save({ times: Object.fromEntries(SLOTS.map(s => [s, e.target.elements[s].value])) }, "시간을 저장했습니다.")); } },
      h("div.pair", {}, SLOTS.map(s => h("label.field", {}, h("span", {}, SLOT[s]), h("input.input", { type: "time", name: s, value: me.times[s], required: true })))), h("button.btn", { type: "submit" }, "시간 저장")),
    h("h2", {}, "복약 알림"),
    h("label.check", {}, h("input", { type: "checkbox", checked: me.reminder, onchange: e => busy(e.target, async () => {
      const on = e.target.checked;
      try { if (on) await askPermission(); await save({ reminder: on }, on ? "복약 알림을 켰습니다." : "복약 알림을 껐습니다."); } catch (x) { e.target.checked = !on; throw x; }
    }) }), "약 먹을 시간에 알려 주기"),
    h("p.sub", {}, bridge ? "앱을 닫아도 휴대전화 알림으로 알려 드립니다." : "웹에서는 이 화면이 열려 있는 동안에만 알려 드립니다. 늘 알림을 받으려면 안드로이드 앱을 쓰세요."),
    h("h2", {}, "보호자 알림"),
    h("p", {}, g.on ? h("strong", {}, `켜짐 · ${g.phone}`) : "꺼짐", h("br"), h("span.sub", {}, me.sms_real_available ? (g.real ? "실제 문자를 보냅니다." : "모의 발송 중입니다. 아래 기록에만 남습니다.") : "이 서버는 모의 발송만 합니다. 실제 문자는 나가지 않고 아래 기록에만 남습니다.")),
    g.on ? h("div.stack", {}, me.sms_real_available && h("button.btn", {
      type: "button", onclick: async e => {
        const b = e.currentTarget;
        if (g.real || await confirmBox("실제 문자를 보낼까요?", `앞으로 기록이 없으면 ${g.phone}로 진짜 문자가 갑니다. 보호자에게 먼저 알리셨나요? 문자 요금이 들 수 있습니다.`, "동의하고 켜기"))
          busy(b, async () => { await save({ guardian: g.real ? { real: false } : { real: true, real_consent: true } }, g.real ? "모의 발송으로 바꿨습니다." : "실제 문자를 켰습니다."); redraw(); });
      },
    }, g.real ? "모의 발송으로 바꾸기" : "실제 문자 켜기"), h("button.btn.quiet", { type: "button", onclick: e => busy(e.currentTarget, async () => { await save({ guardian: { on: false } }, "보호자 알림을 껐습니다."); redraw(); }) }, "보호자 알림 끄기"))
      : h("div", {}, h("div.field", {}, h("span", {}, "보호자 전화번호"), gphone, g.phone && h("span.sub", {}, "저장된 번호를 그대로 쓰려면 비워 두세요.")),
        pick("약 시간이 지나고 언제 알릴까요?", [[30, "30분 뒤"], [60, "1시간 뒤"], [120, "2시간 뒤"], [180, "3시간 뒤"]], delay, (v, b) => { delay = v; press(b); }),
        h("label.check", {}, consent, "복용 기록이 없을 때 보호자에게 알리는 데 동의합니다"), err,
        h("button.btn", {
          type: "button", onclick: e => busy(e.currentTarget, async () => {
            err.textContent = "";
            try { await save({ guardian: { ...(gphone.value ? { phone: gphone.value } : {}), delay, on: true, consent: consent.checked } }, "보호자 알림을 켰습니다."); redraw(); } catch (x) { err.textContent = x.message; }
          }),
        }, "보호자 알림 켜기")),
    h("h2", {}, "보호자 알림 기록"),
    items.length ? items.map(m => h("section.card", {}, h("div.row", {}, h("strong", {}, m.created_at.slice(0, 16).replace("T", " ")), h("span.tag", {}, { simulated: "모의 발송", sent: "보냄", failed: "실패", sending: "보내는 중" }[m.status])), h("p.sub", {}, "받는 번호 " + m.to_masked), h("p", {}, m.body))) : h("p.sub", {}, "아직 기록이 없습니다."),
    h("h2", {}, "내 계정"),
    h("div.stack", {}, h("button.btn.quiet", { type: "button", onclick: e => busy(e.currentTarget, async () => { await api("/auth/logout", { method: "POST" }); bridge?.setReminders?.("[]"); state.me = null; go("login"); }) }, "로그아웃"),
      h("details", {}, h("summary.check", {}, "계정과 기록 모두 지우기"), form([h("p.note.warn", {}, "지우면 되돌릴 수 없습니다."), field("비밀번호", { name: "pin", type: "password", inputmode: "numeric", maxlength: "6", autocomplete: "current-password" })], "모두 지우기", async d => {
        if (!(await confirmBox("정말 모두 지울까요?", "약과 복용 기록이 전부 사라지고 되돌릴 수 없습니다.", "모두 지우기", "취소", true))) return;
        await api("/me", { method: "DELETE", body: d }); bridge?.setReminders?.("[]"); state.me = null; toast("계정을 지웠습니다."); go("login");
      }))),
    h("p.sub", {}, "이 앱은 복약 기록을 돕는 도구이며 진단이나 처방을 대신하지 않습니다. 의약품 이름: 건강보험심사평가원 의약품표준코드(공공누리 제1유형)."),
  ].flat(3);
}
