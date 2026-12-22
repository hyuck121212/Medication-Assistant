// 복약 알림. 안드로이드 앱에서는 기기 알람에 맡기고, 웹에서는 화면이 열려 있는 동안만 알린다.
import { api, bridge, toast, speak } from "./lib.js";

const shown = new Set(JSON.parse(sessionStorage.getItem("reminded") || "[]"));
let timers = [];

export async function sync() {
  timers.forEach(clearTimeout);
  timers = [];
  const { on, items } = await api("/reminders");
  if (bridge?.setReminders) return bridge.setReminders(JSON.stringify(on ? items : []));
  for (const i of items) {
    const wait = Date.parse(i.at) - Date.now();
    if (wait > 0 && wait < 864e5) timers.push(setTimeout(() => fire(i), wait));
  }
}

async function fire(i) {
  if (shown.has(i.id)) return;
  const now = await api("/reminders").catch(() => null); // 그사이 완료했거나 시간을 바꿨으면 알리지 않는다
  if (now && !now.on) return;
  const day = await api("/today?date=" + i.id.slice(0, 10)).catch(() => null);
  const slot = day?.slots.find(s => s.slot === i.slot);
  if (slot && slot.done === slot.total) return;
  shown.add(i.id);
  sessionStorage.setItem("reminded", JSON.stringify([...shown]));
  const text = `${i.label} 약 드실 시간입니다. 약 ${slot ? slot.total - slot.done : i.count}개를 확인해 주세요.`;
  toast(text);
  speak(text);
  if (window.Notification?.permission === "granted") new Notification("약을 먹자", { body: text, tag: i.id, icon: "img/icon.svg" });
}

export async function askPermission() {
  if (bridge?.requestNotifications) return bridge.requestNotifications();
  if (window.Notification && Notification.permission === "default") await Notification.requestPermission();
}

export function startReminders(state) {
  const tick = () => state.me && sync().catch(() => {});
  setTimeout(tick, 1500);
  setInterval(tick, 15 * 60e3);
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && tick());
}
