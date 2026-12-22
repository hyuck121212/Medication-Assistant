import { h, icon, api, prefs, hush, toast } from "./lib.js";
import * as V from "./views.js";
import * as C from "./capture.js";
import { startReminders } from "./remind.js";

export const state = { me: null };

// 이름: [제목, 그리는 함수, 로그인 필요 여부, 뒤로 갈 곳]
const ROUTES = {
  login: ["로그인", V.login, false], signup: ["회원가입", V.signup, false, "login"],
  home: [null, V.home, true], capture: ["약봉투 찍기", C.capture, true, "home"], check: ["읽은 내용 확인", C.check, true, "capture"], write: ["직접 입력", C.write, true, "capture"],
  today: ["오늘의 약", V.todayView, true, "home"], history: ["복약 내역", V.history, true, "home"], month: ["이달의 약", V.month, true, "home"],
  meds: ["내 약 목록", V.meds, true, "home"], edit: ["약 정보 수정", C.edit, true, "meds"], chat: ["챗봇", V.chat, true, "home"], settings: ["설정", V.settings, true, "home"],
};

let run = 0;
async function draw() {
  const id = ++run;
  hush();
  const [name, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [title, view, needLogin, back] = ROUTES[name] || ROUTES.home;
  if (!state.me) {
    try { state.me = await api("/me"); } catch (e) { if (e.status !== 401) toast(e.message, true); }
    if (id !== run) return;
  }
  if (needLogin && !state.me) return location.replace("#/login");
  if (!needLogin && state.me) return location.replace("#/home");
  const box = document.getElementById("view"), header = document.getElementById("header"), brand = !back;
  header.replaceChildren(brand
    ? h("h1.brand", {}, h("span", {}, h("b", {}, "약"), "을 먹자"), icon("pill"))
    : h("div.bar", {}, h("a.back.side", { href: "#/" + back }, "← 뒤로"), h("h1", {}, title),
      ["today", "history", "month"].includes(name) ? h("a.side.tochat", { href: "#/chat" }, "챗봇") : h("span.side", {})));
  document.title = title ? `${title} · 약을 먹자` : "약을 먹자";
  box.replaceChildren(h("div.busy", {}, h("div.spin"), "불러오는 중입니다"));
  try {
    const el = await view(new URLSearchParams(query), state);
    if (id !== run) return;
    box.replaceChildren(...[el].flat().filter(Boolean));
  } catch (e) {
    if (id !== run || e.status === 401) return;
    if (!e.status && !(e.status === 0)) console.error(e);
    box.replaceChildren(h("p.error", { role: "alert" }, e.message), h("button.btn.main", { type: "button", onclick: draw }, "다시 불러오기"));
  }
  scrollTo(0, 0);
  box.focus({ preventScroll: true });
}

export const go = to => (location.hash === "#/" + to ? draw() : (location.hash = "#/" + to));
export const redraw = draw;
addEventListener("hashchange", draw);
prefs.apply();
draw();
startReminders(state);
