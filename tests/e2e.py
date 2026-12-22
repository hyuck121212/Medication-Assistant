"""실제 브라우저와 실제 OCR로 전체 흐름을 확인한다. 임시 DB와 빈 포트를 쓰므로 평소 기록은 건드리지 않는다.

실행: python tests/e2e.py [--shots docs/images]
"""
import argparse
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "bag_table.jpg"
DONE = []


def ok(name):
    DONE.append(name)
    print("PASS", name, flush=True)


def serve(db, port):
    env = {**os.environ, "APP_DB": str(db), "PORT": str(port), "PYTHONUTF8": "1", "GUARDIAN_WORKER": "0", "SMS_MODE": "mock"}
    p = subprocess.Popen([sys.executable, "-m", "backend.app"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(300):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
            return p
        except OSError:
            if p.poll() is not None:
                raise SystemExit(p.stderr.read().decode("utf-8", "replace")) from None
            time.sleep(0.2)
    raise SystemExit("서버가 켜지지 않았습니다")


def flow(page, base, shots, restart):
    def shot(name, full=False):
        if shots:
            page.evaluate("document.getElementById('toast').className = ''")
            page.wait_for_timeout(350)
            page.screenshot(path=str(shots / f"{name}.png"), full_page=full)

    def btn(name, exact=False):
        return page.get_by_role("button", name=name, exact=exact)

    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)
    expect(page.get_by_role("button", name="로그인")).to_be_visible()
    shot("01-login")
    page.get_by_role("link", name="회원가입").click()
    page.get_by_label("이름").fill("김가상")
    page.get_by_label("전화번호", exact=True).fill("01000001234")
    page.get_by_label("비밀번호 (숫자 6자리)").fill("123456")
    page.get_by_label("위 내용에 동의합니다").check()
    btn("가입하고 시작하기").click()
    expect(page.get_by_role("alert")).to_contain_text("쉬운 번호")
    page.get_by_label("비밀번호 (숫자 6자리)").fill("482915")
    btn("가입하고 시작하기").click()
    expect(page.get_by_text("오늘은 등록된 약이 없습니다")).to_be_visible()
    ok("회원가입: 쉬운 비밀번호 거절, 가입 뒤 첫 화면")

    page.get_by_role("link", name="약봉투 찍기").click()
    expect(page.get_by_text("잘 읽히게 찍는 방법")).to_be_visible()
    shot("03-capture")
    page.locator("input.file").nth(1).set_input_files(str(SAMPLE))
    expect(btn("약봉투 읽기")).to_be_visible()
    w = page.locator(".editor canvas").bounding_box()
    btn("오른쪽으로").click()
    r = page.locator(".editor canvas").bounding_box()
    assert (w["width"] > w["height"]) != (r["width"] > r["height"]), "회전이 되지 않음"
    btn("왼쪽으로").click()
    a = page.locator(".frame").bounding_box()
    hb = page.locator('.handle[data-k="lt"]').bounding_box()
    page.mouse.move(hb["x"] + 24, hb["y"] + 24)
    page.mouse.down()
    page.mouse.move(hb["x"] + 40, hb["y"] + 34, steps=4)
    page.mouse.up()
    b = page.locator(".frame").bounding_box()
    assert b["x"] > a["x"] + 8 and b["width"] < a["width"] - 8, "자르기 테두리가 움직이지 않음"
    shot("04-crop")
    page.locator('.handle[data-k="lt"]').focus()
    for _ in range(4):
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowUp")
    ok("사진 불러오기, 회전, 자르기(끌기·화살표 키)")
    t = time.time()
    btn("약봉투 읽기").click()
    expect(page.get_by_text(re.compile(r"약 \d+개를 읽었습니다"))).to_be_visible(timeout=60000)
    n = page.locator("section.card:has(.crop)").count()
    ok(f"실제 OCR로 약 {n}개 읽음 ({time.time() - t:.1f}초)")
    shot("05-check")
    shot("05-check-full", True)
    assert page.evaluate("fetch('/api/medications').then(r=>r.json()).then(d=>d.items.length)") == 0
    ok("읽은 직후에는 등록된 약이 0개")
    btn(re.compile("등록하기")).click()
    expect(page.locator(".error", has_text=re.compile("골라|확인|눌러")).first).to_be_visible()
    assert page.evaluate("fetch('/api/medications').then(r=>r.json()).then(d=>d.items.length)") == 0
    ok("확인하지 않고 누르면 등록되지 않음")
    cards = page.locator("section.card:has(.crop)")
    names = []
    for i in range(n):
        c = cards.nth(i)
        names.append(c.get_by_label("약 이름", exact=True).input_value())
        while c.get_by_role("button", name="사진과 같아요").count():
            c.get_by_role("button", name="사진과 같아요").first.click()
        times = int(c.get_by_label("하루 횟수", exact=True).input_value())
        if not c.locator('.chip[aria-pressed="true"]').count():
            for s in {1: ["아침"], 2: ["아침", "저녁"], 3: ["아침", "점심", "저녁"], 4: ["아침", "점심", "저녁", "자기 전"]}[times]:
                c.get_by_role("button", name=s, exact=True).click()
        if not c.get_by_label("1회 복용량").input_value():
            c.get_by_role("button", name="적혀 있지 않아요").click()
        if i == 0:
            c.scroll_into_view_if_needed()
            shot("06-check-slots")
        c.get_by_role("button", name="약봉투와 같아요").click()
        expect(c).to_have_class(re.compile("done"))
    btn("오늘", True).click()
    page.locator("section.card", has_text="그날 처음 먹는 시간").get_by_role("button", name="아침", exact=True).click()
    shot("07-start")
    btn(re.compile("등록하기")).click()
    expect(page.get_by_role("heading", name="오늘의 약")).to_be_visible()
    for name in names:
        expect(page.get_by_text(name).first).to_be_visible()
    ok("약마다 확인하고 시작 시간을 고른 뒤 등록 → 오늘의 약에 표시")
    shot("08-today")
    btn("아침 약 모두 먹었어요").click()
    expect(page.locator("section.card.done", has_text="아침")).to_be_visible()
    shot("09-today-done")
    page.get_by_role("button", name=re.compile("기록 취소")).first.click()
    expect(page.get_by_text("기록을 취소했습니다")).to_be_visible()
    btn("아침 약 모두 먹었어요").click()
    expect(page.locator("section.card.done", has_text="아침")).to_be_visible()
    ok("복용 완료 기록, 취소, 다시 기록")

    page.reload()
    expect(page.locator("section.card.done", has_text="아침")).to_be_visible()
    restart()
    page.reload()
    expect(page.locator("section.card.done", has_text="아침")).to_be_visible()
    ok("새로고침과 서버 재시작 뒤에도 로그인과 기록 유지")

    page.goto(base + "/#/home")
    expect(page.get_by_text(re.compile("번 중 .*번 완료"))).to_be_visible()
    shot("02-home")
    page.get_by_role("link", name="복약 내역").click()
    expect(page.get_by_role("heading", name="복약 내역")).to_be_visible()
    expect(page.locator(".tag.done").first).to_be_visible()
    shot("10-history")
    page.get_by_label("시작").fill("2020-01-01")
    page.get_by_label("끝").fill("2019-01-01")
    btn("이 기간 보기").click()
    expect(page.get_by_role("alert")).to_contain_text("늦습니다")
    btn("한 달", True).click()
    expect(page.locator(".tag.done").first).to_be_visible()
    ok("복약 내역 기간 조회와 잘못된 기간 안내")
    page.goto(base + "/#/month")
    expect(page.locator(".cal .today")).to_be_visible()
    shot("11-month")
    btn("다음 달").click()
    btn("이전 달").click()
    page.locator(".cal .today").click()
    expect(page.get_by_role("heading", name="오늘의 약")).to_be_visible()
    ok("달력 표시, 달 이동, 날짜 눌러 그날 기록 보기")

    page.get_by_role("link", name="챗봇").click()
    btn("아침 약 먹었나?").click()
    expect(page.locator(".bubble").last).to_contain_text("완료로 기록한 약")
    page.get_by_label("질문").fill("술 마셔도 돼?")
    btn("보내기").click()
    expect(page.locator(".bubble").last).to_contain_text("약사나 의사")
    shot("12-chat")
    ok("챗봇: 기록 조회, 치료 조언은 거절")

    page.goto(base + "/#/settings")
    btn("아주 크게").click()
    assert page.evaluate("getComputedStyle(document.documentElement).fontSize") == "24px"
    for v in ("home", "today", "month", "settings", "history", "meds", "write", "capture", "chat"):
        page.goto(f"{base}/#/{v}")
        page.wait_for_timeout(400)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{v} 화면이 가로로 넘침"
    page.goto(base + "/#/today")
    expect(page.locator(".daynav")).to_be_visible()
    shot("13-large-text")
    page.goto(base + "/#/settings")
    btn("또렷하게").click()
    page.goto(base + "/#/home")
    expect(page.locator(".grid")).to_be_visible()
    shot("14-high-contrast")
    page.goto(base + "/#/settings")
    btn("보통", True).click()
    btn("기본", True).click()
    ok("글자 크기, 또렷한 색, 가장 큰 글자에서도 가로 넘침 없음")
    page.get_by_label("약 먹을 시간에 알려 주기").check()
    expect(page.get_by_text("복약 알림을 켰습니다")).to_be_visible()
    page.get_by_label("보호자 전화번호").fill("01000005678")
    btn("보호자 알림 켜기").click()
    expect(page.locator(".error", has_text="동의해야")).to_be_visible()
    page.get_by_label("복용 기록이 없을 때 보호자에게 알리는 데 동의합니다").check()
    btn("보호자 알림 켜기").click()
    expect(page.get_by_text("켜짐 · 010-****-5678")).to_be_visible()
    shot("15-settings", True)
    ok("복약 알림과 보호자 알림: 동의 없이는 켜지지 않음, 번호는 가려서 표시")

    page.goto(base + "/#/meds")
    page.get_by_role("link", name="수정").first.click()
    page.get_by_label("메모 (선택)").fill("흰색 둥근 약")
    btn("약봉투와 같게 고쳤어요. 저장").click()
    expect(page.get_by_text("흰색 둥근 약")).to_be_visible()
    shot("16-meds")
    before = btn("목록에서 빼기", True).count()
    btn("목록에서 빼기", True).first.click()
    page.locator("dialog").get_by_role("button", name="목록에서 빼기").click()
    expect(page.get_by_text("목록에서 뺐습니다")).to_be_visible()
    expect(btn("목록에서 빼기", True)).to_have_count(before - 1)
    ok("약 수정, 목록에서 빼기")

    page.goto(base + "/#/write")
    c = page.locator("section.card").first
    c.get_by_label("약 이름", exact=True).fill("아모디핀정")
    expect(c.locator(".cand").first).to_be_visible(timeout=15000)
    shot("17-write")
    c.locator(".cand").first.click()
    c.get_by_label("하루 횟수", exact=True).fill("1")
    c.get_by_label("복용 기간", exact=True).fill("30")
    c.get_by_label("1회 복용량").fill("0.5")
    c.get_by_label("단위").select_option("정")
    c.get_by_role("button", name="저녁", exact=True).click()
    c.get_by_role("button", name="내용이 맞아요").click()
    btn("내일", True).click()
    page.locator("section.card", has_text="그날 처음 먹는 시간").get_by_role("button", name="저녁", exact=True).click()
    btn("등록하기", True).click()
    expect(page.get_by_text("1회량")).not_to_have_count(0)
    expect(page.get_by_text("0.5정").first).to_be_visible()
    ok("직접 입력, 공식 의약품 목록 검색, 0.5정 등록")

    page.goto(base + "/#/settings")
    btn("로그아웃").click()
    expect(btn("로그인")).to_be_visible()
    page.goto(base + "/#/today")
    expect(btn("로그인")).to_be_visible()
    page.get_by_label("전화번호").fill("01000001234")
    page.get_by_label("비밀번호 (숫자 6자리)").fill("999999")
    btn("로그인").click()
    expect(page.get_by_role("alert")).to_contain_text("맞지 않습니다")
    page.get_by_label("비밀번호 (숫자 6자리)").fill("482915")
    btn("로그인").click()
    expect(page.locator(".grid")).to_be_visible()
    ok("로그아웃, 로그인 필요, 틀린 비밀번호, 다시 로그인")
    page.route("**/api/today*", lambda r: r.abort())
    page.goto(base + "/#/today")
    expect(page.get_by_text("서버에 연결하지 못했습니다")).to_be_visible()
    page.unroute("**/api/today*")
    btn("다시 불러오기").click()
    expect(page.locator(".daynav")).to_be_visible()
    ok("연결 실패 안내와 다시 불러오기")
    remind(page.context, base)
    assert not errors, errors
    ok("화면 스크립트 오류 없음")


def remind(ctx, base):
    """서버가 알려 준 시각이 되면 실제로 알리는지 본다. 기다리지 않도록 일정 응답만 2초 뒤로 바꾼다."""
    p = ctx.new_page()
    p.add_init_script("""window.fired = [];
        window.Notification = class { constructor(t, o) { fired.push(o.body); } static permission = 'granted'; static requestPermission = async () => 'granted'; };
        speechSynthesis.speak = u => fired.push('voice:' + u.text);""")
    item = {}

    def reminders(r):
        item.setdefault("at", time.time() + 4)
        r.fulfill(json={"on": True, "items": [{"id": f"2030-01-0{n}-evening", "slot": "evening", "label": "저녁", "count": 2,
                                               "at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(item["at"] + n))} for n in (1, 2)]})

    def today(r):  # 첫 번째 일정은 아직 남았고, 두 번째 일정은 그사이 모두 완료했다
        done = 2 if "2030-01-02" in r.request.url else 0
        r.fulfill(json={"slots": [{"slot": "evening", "done": done, "total": 2, "doses": []}], "done": done, "total": 2})
    p.route("**/api/reminders", reminders)
    p.route("**/api/today?date=2030*", today)
    p.goto(base)
    p.wait_for_timeout(8000)
    got = p.evaluate("fired")
    assert sorted(got) == sorted(["저녁 약 드실 시간입니다. 약 2개를 확인해 주세요.", "voice:저녁 약 드실 시간입니다. 약 2개를 확인해 주세요."]), got
    p.close()
    ok("복약 알림: 시간이 되면 한 번만 알림과 음성, 이미 완료한 시간대는 조용함")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--channel", default="msedge")
    a = ap.parse_args()
    if a.shots:
        a.shots.mkdir(parents=True, exist_ok=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        srv = [serve(Path(tmp) / "e2e.sqlite3", port)]

        def restart():
            srv[0].kill()
            srv[0].wait()
            srv[0] = serve(Path(tmp) / "e2e.sqlite3", port)
        try:
            with sync_playwright() as p:
                b = p.chromium.launch(channel=a.channel)
                page = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, locale="ko-KR", timezone_id="Asia/Seoul").new_page()
                page.set_default_timeout(10000)
                try:
                    flow(page, f"http://127.0.0.1:{port}", a.shots, restart)
                except BaseException:
                    page.screenshot(path=str(Path(tempfile.gettempdir()) / "e2e-fail.png"))
                    raise
                b.close()
        finally:
            srv[0].kill()
            srv[0].wait()
    print(f"\n{len(DONE)}개 항목 통과")


if __name__ == "__main__":
    main()
