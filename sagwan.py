import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

# 설정 (채널 ID: 남궁혁)
CHANNEL_ID = "2cc562e9370970d567c1a25c5c7d0e77"
API_URL = f"https://api.chzzk.naver.com/service/v2/channels/{CHANNEL_ID}/live-detail"
YOUTUBE_CHANNEL_ID = "UCRLoyYlPR9ufzlbeI9lLDqg"
YOUTUBE_HANDLE = "@남궁혁"
YOUTUBE_CHANNEL_URL = f"https://www.youtube.com/channel/{YOUTUBE_CHANNEL_ID}"
YOUTUBE_LIVE_URL = f"{YOUTUBE_CHANNEL_URL}/live"

START_CHECK_INTERVAL_SECONDS = 60   # 방송 시작 전 탐지 간격 (1분)
LIVE_CHECK_INTERVAL_SECONDS = 300   # 방송 중 탐지 간격 (5분)
SAME_TITLE_LIMIT = 3                # 동일 제목 연속 감지 횟수 제한
INITIAL_WAIT_MINUTES = 10           # 실행 후 방송 시작까지 최대 대기 시간(분)

# Set DISCORD_WEBHOOK_URL in the environment (GitHub Actions Secret for cloud runs).
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}
YOUTUBE_HEADERS = {
    **HEADERS,
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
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
                print(f"[{now}] 치지직 API 에러: {e} ({delay}초 후 재시도)")
                time.sleep(delay)
            else:
                print(f"[{now}] 치지직 API 에러: {e} (재시도 횟수 초과, 다음 주기에 다시 시도)")
    return None


def _extract_player_response(html):
    """Extract ytInitialPlayerResponse JSON object from a YouTube HTML page."""
    marker = "ytInitialPlayerResponse"
    idx = html.find(marker)
    if idx == -1:
        return None
    brace_idx = html.find("{", idx)
    if brace_idx == -1:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html, brace_idx)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def get_youtube_live_info(live_url=YOUTUBE_LIVE_URL):
    """Return normalized YouTube Live status dict, or None on fetch/parse error."""
    retry_delays = (5, 10, 20)
    for attempt in range(len(retry_delays) + 1):
        try:
            request = Request(live_url, headers=YOUTUBE_HEADERS)
            with urlopen(request, timeout=15) as response:
                final_url = getattr(response, "url", live_url)
                if "consent.youtube.com" in final_url:
                    now = datetime.now().strftime("%H:%M:%S")
                    print(f"[{now}] 유튜브 동의 페이지 리다이렉트 감지 (다음 주기에 다시 시도)")
                    return None
                html = response.read().decode("utf-8", errors="replace")

            player_response = _extract_player_response(html)
            if player_response is None:
                if "ytInitialData" in html:
                    return {
                        "status": "CLOSE",
                        "liveTitle": "",
                        "videoId": None,
                        "channelName": "남궁혁",
                    }
                raise ValueError("유튜브 페이지 파싱 실패")

            vd = player_response.get("videoDetails") or {}
            mf = (player_response.get("microformat") or {}).get("playerMicroformatRenderer") or {}
            lbd = mf.get("liveBroadcastDetails") or {}
            is_live = bool(vd.get("isLive")) and bool(lbd.get("isLiveNow", vd.get("isLive")))
            return {
                "status": "OPEN" if is_live else "CLOSE",
                "liveTitle": (vd.get("title") or "").strip() if is_live else "",
                "videoId": vd.get("videoId"),
                "channelName": (vd.get("author") or "남궁혁").strip(),
            }
        except Exception as e:
            now = datetime.now().strftime("%H:%M:%S")
            if attempt < len(retry_delays):
                delay = retry_delays[attempt]
                print(f"[{now}] 유튜브 조회 에러: {e} ({delay}초 후 재시도)")
                time.sleep(delay)
            else:
                print(f"[{now}] 유튜브 조회 에러: {e} (재시도 횟수 초과, 다음 주기에 다시 시도)")
    return None


def fetch_platform_status(platform_key):
    """Fetch normalized {status, liveTitle, channelName, watchUrl} for a platform."""
    if platform_key == "chzzk":
        content = get_live_info()
        if not content:
            return None
        return {
            "status": content.get("status", ""),
            "liveTitle": (content.get("liveTitle") or "").strip(),
            "channelName": content.get("channel", {}).get("channelName", "") or "남궁혁",
            "watchUrl": f"https://chzzk.naver.com/live/{CHANNEL_ID}",
        }

    content = get_youtube_live_info()
    if not content:
        return None
    video_id = content.get("videoId")
    watch_url = f"https://www.youtube.com/watch?v={video_id}" if video_id else YOUTUBE_LIVE_URL
    return {
        "status": content.get("status", ""),
        "liveTitle": (content.get("liveTitle") or "").strip(),
        "channelName": content.get("channelName") or "남궁혁",
        "watchUrl": watch_url,
    }


def _build_webhook_url(base_url, wait=True, thread_id=None):
    parts = urlsplit(base_url)
    query = dict(parse_qsl(parts.query))
    if wait:
        query["wait"] = "true"
    if thread_id:
        query["thread_id"] = str(thread_id)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _build_forum_thread_name(stream_title=None, fallback="남궁혁 방송시작!"):
    date_text = datetime.now().strftime("%Y-%m-%d")
    body = (stream_title or "").strip() or fallback
    return f"{date_text} {body}"[:100]


def post_discord(
    title,
    description,
    color,
    channel_name,
    old_title=None,
    new_title=None,
    content=None,
    plain_text=False,
    thread_id=None,
    thread_name=None,
):
    if not DISCORD_WEBHOOK_URL:
        print("       >> [Discord] DISCORD_WEBHOOK_URL 환경변수가 설정되지 않아 전송할 수 없습니다.")
        return False, None

    fields = []

    # 제목 변경 또는 방송 시작일 때 새 제목 추가
    if new_title is not None:
        fields.append({"name": "새 제목", "value": str(new_title), "inline": False})
    if old_title is not None:
        fields.append({"name": "이전 제목", "value": str(old_title), "inline": False})

    embed = {
        "title": title,
        "description": description,
        "color": color,
        "fields": fields,
        "footer": {"text": "치지직 · 유튜브 실시간 감지기"},
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    if plain_text and content is not None:
        message = {"content": content}
    else:
        message = {"embeds": [embed]}
        if content is not None:
            message["content"] = content

    if thread_name and not thread_id:
        message["thread_name"] = str(thread_name)[:100]

    target_url = _build_webhook_url(DISCORD_WEBHOOK_URL, wait=True, thread_id=thread_id)
    try:
        payload = json.dumps(message).encode("utf-8")
        request = Request(
            target_url,
            data=payload,
            headers={
                **HEADERS,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            method="POST"
        )
        with urlopen(request, timeout=10) as res:
            raw_body = res.read().decode("utf-8", errors="replace")
            if res.status in (200, 204):
                created_thread_id = thread_id
                if raw_body:
                    try:
                        res_data = json.loads(raw_body)
                        if isinstance(res_data, dict):
                            created_thread_id = res_data.get("channel_id") or res_data.get("id") or created_thread_id
                    except json.JSONDecodeError:
                        pass
                print("       >> [Discord] 알림 전송 완료!")
                return True, created_thread_id
            print(f"       >> [Discord] 전송 실패 (HTTP {res.status})")
            return False, None
    except HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        if thread_name and not thread_id and "220003" in detail:
            print("       >> [Discord] 포럼 채널 웹훅이 아닙니다(220003). 일반 채널 전송으로 대체합니다.")
            return post_discord(
                title=title,
                description=description,
                color=color,
                channel_name=channel_name,
                old_title=old_title,
                new_title=new_title,
                content=content,
                plain_text=plain_text,
            )
        print(f"       >> [Discord] 전송 실패 (HTTP {e.code}): {detail}")
        return False, None
    except Exception as e:
        print(f"       >> [Discord] 전송 실패: {e}")
        return False, None


def send_discord(
    title,
    description,
    color,
    channel_name,
    old_title=None,
    new_title=None,
    content=None,
    plain_text=False,
    thread_id=None,
    thread_name=None,
):
    ok, _ = post_discord(
        title=title,
        description=description,
        color=color,
        channel_name=channel_name,
        old_title=old_title,
        new_title=new_title,
        content=content,
        plain_text=plain_text,
        thread_id=thread_id,
        thread_name=thread_name,
    )
    return ok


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

    active_thread_id = monitor_state.get("thread_id") if monitor_state is not None else None
    sent, created_thread_id = post_discord(
        title="📢 방송 제목 변경!",
        description="방송 제목이 변경되었습니다. (수동 전송)",
        color=5814783,
        channel_name="남궁혁",
        old_title=old_title or None,
        new_title=new_title,
        thread_id=active_thread_id,
        thread_name=None if active_thread_id else _build_forum_thread_name(new_title, "수동 방송 제목 변경"),
    )
    if sent and monitor_state is not None:
        with monitor_state["lock"]:
            monitor_state["last_title"] = new_title
            if created_thread_id and not monitor_state.get("thread_id"):
                monitor_state["thread_id"] = created_thread_id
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


PLATFORMS = (
    {
        "key": "chzzk",
        "label": "치지직",
        "start_emoji": "🥟",
        "default_url": f"https://chzzk.naver.com/live/{CHANNEL_ID}",
    },
    {
        "key": "youtube",
        "label": "유튜브",
        "start_emoji": "▶️",
        "default_url": YOUTUBE_LIVE_URL,
    },
)


def _record_title(broadcast_titles, monitor_state, title):
    if not title:
        return
    if title not in broadcast_titles:
        broadcast_titles.append(title)
        with monitor_state["lock"]:
            monitor_state["broadcast_titles"] = list(broadcast_titles)


def main():
    if not DISCORD_WEBHOOK_URL:
        print("[오류] DISCORD_WEBHOOK_URL 환경변수가 설정되지 않았습니다.")
        print("GitHub Actions Secrets 또는 환경변수에 DISCORD_WEBHOOK_URL을 설정해주세요.")
        sys.exit(1)

    print("=" * 50)
    print(" 치지직 · 유튜브 방송 감지기")
    print(f" 치지직 ID    : {CHANNEL_ID}")
    print(f" 유튜브 채널  : {YOUTUBE_HANDLE} ({YOUTUBE_CHANNEL_ID})")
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
        "thread_id": None,
        "lock": threading.Lock(),
    }
    threading.Thread(target=manual_hotkey_listener, args=(monitor_state,), daemon=True).start()

    states = {
        cfg["key"]: {
            "was_open": False,
            "is_open": False,
            "last_title": None,
            "watch_url": cfg["default_url"],
            "channel_name": "남궁혁",
        }
        for cfg in PLATFORMS
    }

    same_title_count = 0
    thread_id = None
    broadcast_date = None
    broadcast_titles = []
    wait_started_at = time.monotonic()
    initial_wait_seconds = INITIAL_WAIT_MINUTES * 60

    while True:
        with monitor_state["lock"]:
            if monitor_state["last_title"] is not None:
                states["chzzk"]["last_title"] = monitor_state["last_title"]
            same_title_count = monitor_state["same_title_count"]
            if monitor_state["thread_id"] is not None:
                thread_id = monitor_state["thread_id"]

        now = datetime.now().strftime("%H:%M:%S")
        activity_this_cycle = False
        closed_this_cycle = []

        for cfg in PLATFORMS:
            key = cfg["key"]
            label = cfg["label"]
            state = states[key]
            info = fetch_platform_status(key)

            if not info:
                print(f"[{now}] {label} 응답 없음. 재시도 대기 중...")
                continue

            current_title = info["liveTitle"]
            channel_name = info["channelName"]
            status = info["status"]
            watch_url = info["watchUrl"]
            state["channel_name"] = channel_name

            if status == "CLOSE":
                if state["is_open"]:
                    state["is_open"] = False
                    closed_this_cycle.append((cfg, state))

            elif status == "OPEN":
                state["is_open"] = True
                state["watch_url"] = watch_url

                if not state["was_open"]:
                    state["was_open"] = True
                    if broadcast_date is None:
                        broadcast_date = datetime.now()
                        monitor_state["broadcast_date"] = broadcast_date
                    _record_title(broadcast_titles, monitor_state, current_title)
                    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(f"\n[{now_full}] ★ {label} 방송 시작 감지! ★ [{channel_name}] {current_title}")
                    ok, created_thread_id = post_discord(
                        title=f"{cfg['start_emoji']} 남궁혁 방송시작! ({label})",
                        description="사관봇이 일하는 중입니다 💪",
                        color=5763719,  # 초록색
                        channel_name=channel_name,
                        new_title=current_title,
                        thread_id=thread_id,
                        thread_name=None if thread_id else _build_forum_thread_name(current_title),
                    )
                    if ok and created_thread_id and not thread_id:
                        thread_id = created_thread_id
                        with monitor_state["lock"]:
                            monitor_state["thread_id"] = thread_id
                    state["last_title"] = current_title
                    if key == "chzzk":
                        with monitor_state["lock"]:
                            monitor_state["last_title"] = current_title
                    activity_this_cycle = True

                elif current_title != state["last_title"]:
                    _record_title(broadcast_titles, monitor_state, current_title)
                    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(f"\n[{now_full}] ★ {label} 방송 제목 변동 감지! ★")
                    print(f"       [이전] {state['last_title']}")
                    print(f"       [변경] {current_title}")
                    post_discord(
                        title=f"📢 방송 제목 변경! ({label})",
                        description="방송 제목이 변경되었습니다.",
                        color=5814783,  # 보라색
                        channel_name=channel_name,
                        old_title=state["last_title"],
                        new_title=current_title,
                        thread_id=thread_id,
                    )
                    state["last_title"] = current_title
                    if key == "chzzk":
                        with monitor_state["lock"]:
                            monitor_state["last_title"] = current_title
                    activity_this_cycle = True

        any_open = any(s["is_open"] for s in states.values())
        any_was_open = any(s["was_open"] for s in states.values())

        if closed_this_cycle:
            now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if any_open:
                for cfg, state in closed_this_cycle:
                    print(f"\n[{now_full}] {cfg['label']} 방송이 종료되었습니다. (다른 플랫폼 감시 계속)")
            else:
                print(f"\n[{now_full}] 방송이 종료되었습니다. 감시를 종료합니다.")
                if states["chzzk"]["was_open"]:
                    print("방송 종료 1시간 후 치지직 다시보기 요약을 전송합니다.")
                    time.sleep(3600)
                    replay_url = get_replay_url(broadcast_date)
                else:
                    replay_url = None
                summary = build_replay_summary(broadcast_date, broadcast_titles, replay_url)
                post_discord(
                    title="📼 당일 라이브 다시보기",
                    description="방송 제목 기록과 다시보기 링크입니다.",
                    color=9807270,
                    channel_name="남궁혁",
                    content=summary,
                    plain_text=True,
                    thread_id=thread_id,
                    thread_name=None if thread_id else _build_forum_thread_name(fallback="당일 라이브 다시보기"),
                )
                sys.exit(0)

        if any_open:
            if activity_this_cycle:
                same_title_count = 1
                with monitor_state["lock"]:
                    monitor_state["same_title_count"] = same_title_count
            else:
                same_title_count += 1
                with monitor_state["lock"]:
                    monitor_state["same_title_count"] = same_title_count
                active_summary = " | ".join(
                    f"{cfg['label']}: {states[cfg['key']]['last_title']}"
                    for cfg in PLATFORMS
                    if states[cfg["key"]]["is_open"]
                )
                print(f"[{now}] 감시 중 ({same_title_count}/{SAME_TITLE_LIMIT}): {active_summary}")

                if same_title_count >= SAME_TITLE_LIMIT:
                    print(f"\n[{now}] 동일 제목이 {SAME_TITLE_LIMIT}회 감지되어 1시간 동안 대기합니다.")
                    post_discord(
                        title="⏳ 잠시 휴식 중",
                        description=f"동일한 제목으로 {SAME_TITLE_LIMIT}번 감지되어 1시간 동안 감지를 일시 중단합니다.",
                        color=15844367,  # 주황색
                        channel_name="남궁혁",
                        new_title=active_summary,
                        thread_id=thread_id,
                    )
                    time.sleep(3600)
                    same_title_count = 0
                    with monitor_state["lock"]:
                        monitor_state["same_title_count"] = 0
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] 1시간 대기 완료. 감지를 재개합니다.")
                    continue
        elif not any_was_open:
            elapsed = time.monotonic() - wait_started_at
            if elapsed < initial_wait_seconds:
                remaining_min = max(1, int((initial_wait_seconds - elapsed + 59) // 60))
                print(f"[{now}] 방송 대기 중... (최대 {INITIAL_WAIT_MINUTES}분 대기, 약 {remaining_min}분 남음)")
            else:
                now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                print(f"[{now_full}] {INITIAL_WAIT_MINUTES}분 동안 방송이 시작되지 않아 프로그램을 종료합니다.")
                post_discord(
                    title="📴 현재 방송이 진행중이 아닙니다.",
                    description=f"{INITIAL_WAIT_MINUTES}분 동안 치지직·유튜브 방송이 시작되지 않아 감지기를 종료합니다.",
                    color=9807270,  # 회색
                    channel_name="남궁혁",
                    thread_name=_build_forum_thread_name(fallback="방송 미진행"),
                )
                sys.exit(0)

        time.sleep(LIVE_CHECK_INTERVAL_SECONDS if any_was_open else START_CHECK_INTERVAL_SECONDS)


def launch_gui():
    """Small click-to-start window for running the monitor without a console command."""
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("치지직 · 유튜브 방송 감지기")
    root.geometry("380x170")
    root.resizable(False, False)
    status = tk.StringVar(value="버튼을 누르면 방송 감지를 시작합니다.")

    tk.Label(root, text="치지직 · 유튜브 방송 감지기", font=("맑은 고딕", 15, "bold")).pack(pady=(22, 8))
    tk.Label(root, textvariable=status, wraplength=340).pack(pady=4)

    def start_monitor():
        button.config(state="disabled")
        status.set("감시 중입니다. 창을 닫으면 종료됩니다.")

        def run():
            try:
                main()
            except SystemExit as exc:
                if exc.code in (None, 0):
                    root.after(0, lambda: status.set("감지가 종료되었습니다."))
                else:
                    root.after(0, lambda: status.set("오류로 인해 감지가 종료되었습니다."))
                root.after(0, lambda: button.config(state="normal"))
            except Exception as exc:
                root.after(0, lambda err=exc: messagebox.showerror("실행 오류", str(err), parent=root))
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
