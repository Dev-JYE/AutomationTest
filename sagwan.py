import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# 설정 (채널 ID: 남궁혁)
CHANNEL_ID = "2cc562e9370970d567c1a25c5c7d0e77"
API_URL = f"https://api.chzzk.naver.com/service/v2/channels/{CHANNEL_ID}/live-detail"
START_CHECK_INTERVAL_SECONDS = 60   # 방송 시작 전 탐지 간격 (1분)
LIVE_CHECK_INTERVAL_SECONDS = 300   # 방송 중 탐지 간격 (5분)
SAME_TITLE_LIMIT = 3                # 동일 제목 연속 감지 횟수 제한
INITIAL_WAIT_MINUTES = 10           # 실행 후 방송 시작까지 최대 대기 시간(분)

# Set DISCORD_WEBHOOK_URL in the environment (GitHub Actions Secret for cloud runs).
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def get_live_info():
    retry_delays = (5, 10, 20)
    for attempt in range(len(retry_delays) + 1):
        try:
            request = Request(API_URL, headers=HEADERS)
            with urlopen(request, timeout=10) as response:
                if response.status == 200:
                    return json.loads(response.read().decode("utf-8")).get("content")
        except Exception as e:
            now = datetime.now().strftime("%H:%M:%S")
            if attempt < len(retry_delays):
                delay = retry_delays[attempt]
                print(f"[{now}] API 에러: {e} ({delay}초 후 재시도)")
                time.sleep(delay)
            else:
                print(f"[{now}] API 에러: {e} (재시도 횟수 초과, 다음 주기에 다시 시도)")
    return None


def send_discord(title, description, color, channel_name, old_title=None, new_title=None, content=None, plain_text=False):
    if not DISCORD_WEBHOOK_URL:
        print("       >> [Discord] DISCORD_WEBHOOK_URL 환경변수가 설정되지 않아 전송할 수 없습니다.")
        return False

    fields = []

    # 제목 변경 또는 방송 시작일 때 새 제목 추가
    if new_title is not None:
        fields.append({"name": "새 제목", "value": str(new_title), "inline": False})
    if old_title is not None:
        fields.append({"name": "이전 제목", "value": str(old_title), "inline": False})

    fields.append({
        "name": "방송 링크",
        "value": f"[치지직 바로가기](https://chzzk.naver.com/live/{CHANNEL_ID})",
        "inline": False
    })

    embed = {
        "title": title,
        "description": description,
        "color": color,
        "fields": fields,
        "footer": {"text": "치지직 실시간 감지기"},
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    try:
        if plain_text and content is not None:
            message = {"content": content}
        else:
            message = {"embeds": [embed]}
            if content is not None:
                message["content"] = content
        payload = json.dumps(message).encode("utf-8")
        request = Request(
            DISCORD_WEBHOOK_URL,
            data=payload,
            headers={
                **HEADERS,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            method="POST"
        )
        with urlopen(request, timeout=10) as res:
            if res.status in (200, 204):
                print("       >> [Discord] 알림 전송 완료!")
                return True
            else:
                print(f"       >> [Discord] 전송 실패 (HTTP {res.status})")
                return False
    except HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        print(f"       >> [Discord] 전송 실패 (HTTP {e.code}): {detail}")
        return False
    except Exception as e:
        print(f"       >> [Discord] 전송 실패: {e}")
        return False


def build_broadcast_summary(broadcast_date, titles):
    date_text = broadcast_date.strftime("%Y-%m-%d")
    title_text = " [br] ".join(titles) if titles else "(제목 기록 없음)"
    return f"**||** {date_text} **||** {title_text} **||** - **||** - **||** {{replay}} **||**"


def get_replay_url(broadcast_date):
    """Return the latest replay URL for the broadcast day, if it is available."""
    videos_url = (
        f"https://api.chzzk.naver.com/service/v1/channels/{CHANNEL_ID}/videos"
        "?sortType=LATEST&pagingType=PAGE&page=0&size=30"
    )
    try:
        request = Request(videos_url, headers=HEADERS)
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
        videos = (payload.get("content") or {}).get("data") or []
        broadcast_day = broadcast_date.strftime("%Y-%m-%d")
        for video in videos:
            if video.get("videoType") != "REPLAY":
                continue
            published = video.get("publishDate") or video.get("liveOpenDate") or ""
            if not published.startswith(broadcast_day):
                continue
            video_no = video.get("videoNo")
            if video_no:
                return f"https://chzzk.naver.com/video/{video_no}"
    except Exception as e:
        print(f"다시보기 조회 실패: {e}")
    return None


def build_replay_summary(broadcast_date, titles, replay_url):
    if replay_url:
        replay_target = replay_url.replace("https://", "https\\://")
        replay = f"[[{replay_target}|[[파일:치지직 아이콘.svg|width=17]]]]"
    else:
        replay = "-"
    return build_broadcast_summary(broadcast_date, titles).replace("{replay}", replay)


def send_manual_title_change(monitor_state=None):
    print("수동 방송 제목 변경 알림")
    old_title = monitor_state.get("last_title") if monitor_state is not None else None
    if old_title:
        print(f"이전 제목 (자동 입력): {old_title}")
    else:
        old_title = input("이전 제목 (감지된 제목 없음, 없으면 Enter): ").strip()
    new_title = input("새 제목: ").strip()
    if not new_title:
        print("새 제목이 비어 있어 전송하지 않았습니다.")
        return

    sent = send_discord(
        title="📢 방송 제목 변경!",
        description="방송 제목이 변경되었습니다. (수동 전송)",
        color=5814783,
        channel_name="남궁혁",
        old_title=old_title or None,
        new_title=new_title
    )
    if sent and monitor_state is not None:
        with monitor_state["lock"]:
            monitor_state["last_title"] = new_title
            if new_title and new_title not in monitor_state["broadcast_titles"]:
                monitor_state["broadcast_titles"].append(new_title)
            monitor_state["same_title_count"] = 0


def manual_hotkey_listener(monitor_state):
    if not sys.stdin.isatty():
        return

    if os.name == "nt":
        import msvcrt

        while True:
            try:
                key = msvcrt.getwch()
            except KeyboardInterrupt:
                return
            if key.lower() == "m":
                send_manual_title_change(monitor_state)

    import termios
    import tty

    fd = sys.stdin.fileno()
    while True:
        previous_mode = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            key = sys.stdin.read(1)
        except KeyboardInterrupt:
            return
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, previous_mode)

        if not key:
            return
        if key.lower() == "m":
            send_manual_title_change(monitor_state)


def main():
    if not DISCORD_WEBHOOK_URL:
        print("[오류] DISCORD_WEBHOOK_URL 환경변수가 설정되지 않았습니다.")
        print("GitHub Actions Secrets 또는 환경변수에 DISCORD_WEBHOOK_URL을 설정해주세요.")
        sys.exit(1)

    print("=" * 50)
    print(" 치지직(CHZZK) 방송 감지기")
    print(f" 채널 ID      : {CHANNEL_ID}")
    print(" 디스코드 알림: 활성화")
    print(f" 확인 주기    : 시작 전 {START_CHECK_INTERVAL_SECONDS}초(1분) / 방송 중 {LIVE_CHECK_INTERVAL_SECONDS}초(5분)")
    print(f" 시작 대기    : 방송 미진행 시 최대 {INITIAL_WAIT_MINUTES}분 대기")
    print(f" 제한 조건    : 동일 제목 {SAME_TITLE_LIMIT}회 감지 시 1시간 휴식")
    print(" 수동 알림    : m 키를 누르면 제목을 입력해 Discord로 전송")
    print("=" * 50)

    monitor_state = {
        "last_title": None,
        "broadcast_titles": [],
        "same_title_count": 0,
        "lock": threading.Lock(),
    }
    threading.Thread(target=manual_hotkey_listener, args=(monitor_state,), daemon=True).start()

    last_title = None
    was_open = False        # 이전에 방송이 열렸던 적이 있는지 여부
    same_title_count = 0    # 동일 제목 연속 감지 카운트
    broadcast_date = None
    broadcast_titles = []
    wait_started_at = time.monotonic()
    initial_wait_seconds = INITIAL_WAIT_MINUTES * 60

    while True:
        content = get_live_info()

        if content:
            current_title = (content.get("liveTitle") or "").strip()
            channel_name = content.get("channel", {}).get("channelName", "")
            status = content.get("status", "")
            now = datetime.now().strftime("%H:%M:%S")

            if status == "CLOSE":
                if was_open:
                    # 종료 알림과 당일 제목 요약을 먼저 보내고, 1시간 뒤 다시보기 요약을 보냅니다.
                    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(f"\n[{now_full}] 방송이 종료되었습니다. 감시를 종료합니다.")
                    end_summary = build_replay_summary(broadcast_date, broadcast_titles, None)
                    send_discord(
                        title="📴 방송 종료",
                        description="방송이 종료되었습니다.",
                        color=9807270,  # 회색
                        channel_name=channel_name,
                        content=end_summary
                    )
                    print("방송 종료 1시간 후 다시보기 요약을 전송합니다.")
                    time.sleep(3600)
                    replay_url = get_replay_url(broadcast_date)
                    summary = build_replay_summary(broadcast_date, broadcast_titles, replay_url)
                    send_discord(
                        title="📼 당일 라이브 다시보기",
                        description="방송 제목 기록과 다시보기 링크입니다.",
                        color=9807270,
                        channel_name=channel_name,
                        content=summary,
                        plain_text=True
                    )
                    sys.exit(0)
                else:
                    # 아직 방송이 시작 안 된 상태 → 일정 시간 대기 후에도 미진행이면 종료
                    elapsed = time.monotonic() - wait_started_at
                    if elapsed < initial_wait_seconds:
                        remaining_min = max(1, int((initial_wait_seconds - elapsed + 59) // 60))
                        print(f"[{now}] 방송 대기 중... (최대 {INITIAL_WAIT_MINUTES}분 대기, 약 {remaining_min}분 남음)")
                    else:
                        now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        print(f"[{now_full}] {INITIAL_WAIT_MINUTES}분 동안 방송이 시작되지 않아 프로그램을 종료합니다.")
                        send_discord(
                            title="📴 현재 방송이 진행중이 아닙니다.",
                            description=f"{INITIAL_WAIT_MINUTES}분 동안 방송이 시작되지 않아 감지기를 종료합니다.",
                            color=9807270,  # 회색
                            channel_name=channel_name
                        )
                        sys.exit(0)

            elif status == "OPEN":
                with monitor_state["lock"]:
                    last_title = monitor_state["last_title"]
                    same_title_count = monitor_state["same_title_count"]
                if not was_open:
                    # 방송 새로 시작 감지!
                    was_open = True
                    same_title_count = 1
                    broadcast_date = datetime.now()
                    monitor_state["broadcast_date"] = broadcast_date
                    if current_title:
                        broadcast_titles.append(current_title)
                        monitor_state["broadcast_titles"] = broadcast_titles
                    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(f"\n[{now_full}] ★ 방송 시작 감지! ★ [{channel_name}] {current_title}")
                    send_discord(
                        title="🥟 남궁혁 방송시작!",
                        description="사관봇이 일하는 중입니다 💪",
                        color=5763719,  # 초록색
                        channel_name=channel_name,
                        new_title=current_title
                    )
                    last_title = current_title
                    with monitor_state["lock"]:
                        monitor_state["last_title"] = current_title
                        monitor_state["same_title_count"] = same_title_count

                elif current_title != last_title:
                    # 방송 중 제목 변경 감지
                    same_title_count = 1
                    if current_title:
                        broadcast_titles.append(current_title)
                        monitor_state["broadcast_titles"] = broadcast_titles
                    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(f"\n[{now_full}] ★ 방송 제목 변동 감지! ★")
                    print(f"       [이전] {last_title}")
                    print(f"       [변경] {current_title}")
                    send_discord(
                        title="📢 방송 제목 변경!",
                        description="방송 제목이 변경되었습니다.",
                        color=5814783,  # 보라색
                        channel_name=channel_name,
                        old_title=last_title,
                        new_title=current_title
                    )
                    last_title = current_title
                    with monitor_state["lock"]:
                        monitor_state["last_title"] = current_title
                        monitor_state["same_title_count"] = same_title_count

                else:
                    # 동일한 제목이 유지되는 경우
                    same_title_count += 1
                    with monitor_state["lock"]:
                        monitor_state["same_title_count"] = same_title_count
                    print(f"[{now}] 감시 중 ({same_title_count}/{SAME_TITLE_LIMIT}): {current_title}")

                    # 동일 제목이 제한 횟수만큼 감지된 경우
                    if same_title_count >= SAME_TITLE_LIMIT:
                        print(f"\n[{now}] 동일 제목이 {SAME_TITLE_LIMIT}회 감지되어 1시간 동안 대기합니다.")
                        send_discord(
                            title="⏳ 잠시 휴식 중",
                            description=f"동일한 제목으로 {SAME_TITLE_LIMIT}번 감지되어 1시간 동안 감지를 일시 중단합니다.",
                            color=15844367,  # 주황색
                            channel_name=channel_name,
                            new_title=current_title
                        )
                        # 1시간(3600초) 대기 후 카운트 초기화
                        time.sleep(3600)
                        same_title_count = 0
                        with monitor_state["lock"]:
                            monitor_state["same_title_count"] = 0
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] 1시간 대기 완료. 감지를 재개합니다.")
                        continue

        else:
            now = datetime.now().strftime("%H:%M:%S")
            print(f"[{now}] API 응답 없음. 재시도 대기 중...")

        time.sleep(LIVE_CHECK_INTERVAL_SECONDS if was_open else START_CHECK_INTERVAL_SECONDS)


def launch_gui():
    """Small click-to-start window for running the monitor without a console command."""
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("치지직 방송 감지기")
    root.geometry("380x170")
    root.resizable(False, False)
    status = tk.StringVar(value="버튼을 누르면 방송 감지를 시작합니다.")

    tk.Label(root, text="치지직 방송 감지기", font=("맑은 고딕", 15, "bold")).pack(pady=(22, 8))
    tk.Label(root, textvariable=status, wraplength=340).pack(pady=4)

    def start_monitor():
        button.config(state="disabled")
        status.set("감시 중입니다. 창을 닫으면 종료됩니다.")

        def run():
            try:
                main()
            except Exception as exc:
                root.after(0, lambda: messagebox.showerror("실행 오류", str(exc), parent=root))
                root.after(0, lambda: status.set("실행 중 오류가 발생했습니다."))
                root.after(0, lambda: button.config(state="normal"))

        threading.Thread(target=run, daemon=True).start()

    button = tk.Button(root, text="감지 시작", font=("맑은 고딕", 12), width=18, command=start_monitor)
    button.pack(pady=15)
    root.mainloop()


if __name__ == "__main__":
    if "--manual" in sys.argv[1:]:
        send_manual_title_change()
    elif "--console" in sys.argv[1:]:
        main()
    else:
        launch_gui()
