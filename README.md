# Sagwan Chzzk & YouTube Monitor

남궁혁 채널의 **치지직 · 유튜브 라이브** 방송 시작/제목 변경/종료 및 다시보기 요약을 Discord 웹훅으로 알리는 `sagwan.py`를 GitHub Actions에서 실행하기 위한 프로젝트입니다.

## 감시 대상

- **치지직**: 채널 ID `2cc562e9370970d567c1a25c5c7d0e77`
- **유튜브 라이브**: `@남궁혁` (`UCRLoyYlPR9ufzlbeI9lLDqg`)

## 실행 방식

- **트리거**: `workflow_dispatch` (`cron-job.org` 등 외부 스케줄러에서 원하는 시각(예: KST 19:00)에 GitHub API로 호출)
- **감시 주기**:
  - 방송 시작 전: **1분 간격**으로 치지직·유튜브 동시 확인, 최대 **10분** 대기 (미진행 시 종료 알림 후 종료)
  - 방송 시작 후: **5분 간격** 감시 (동일 제목 **3회** 연속 감지 시 1시간 휴식)
- **수동 실행**: GitHub 저장소의 `Actions` 탭에서 `Sagwan Chzzk Monitor` → `Run workflow`로 언제든 실행할 수 있습니다.

## Public GitHub 저장소에 올리기 및 Secret 설정

1. **Public** 새 GitHub 저장소를 생성하고 이 폴더의 파일들을 push합니다. (`DISCORD_WEBHOOK_URL`은 코드에 포함되어 있지 않으며, `수동알림용/`은 `.gitignore`로 제외됩니다.)
2. GitHub 저장소에서 **Settings → Secrets and variables → Actions → New repository secret**으로 이동합니다.
3. 아래 Secret을 추가합니다.
   - **Name**: `DISCORD_WEBHOOK_URL`
   - **Secret**: Discord **포럼(Forum) 채널**의 Webhook URL (방송 시작 시 새 스레드 생성 후 제목 변경·다시보기 요약이 댓글로 달립니다)

## 주의 사항

- **GitHub Actions 실행 시간 제한**: GitHub 호스팅 러너의 단일 Job 최대 실행 시간은 **360분(6시간)** 입니다. Public 저장소에서는 표준 러너가 무료(무제한)로 제공됩니다.
- **로컬 실행**: 로컬에서 실행할 경우 환경변수 `DISCORD_WEBHOOK_URL`을 설정한 뒤 `python sagwan.py --console`로 실행하세요.
