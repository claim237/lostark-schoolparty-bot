# 무료로 24시간 돌리기

운영 봇은 소유자의 Ubuntu 홈서버에서 돌아갑니다. `master`에 push되고 `CI`가 성공하면 `Deploy` 워크플로가 그 서버에서 다시 올립니다. 아래 Oracle / GCP 안내는 서버가 없을 때의 대안입니다.

## 홈서버 자동 배포

Runner는 이 저장소에만 등록되어 있습니다. 이름과 라벨은 `homeserver`, 프로세스는 systemd로 도는 `ghrunner`(nologin, sudo 없음, `docker` 그룹, 홈 `/opt/ghrunner`)입니다. 등록은 끝난 상태이니 다시 만들지 않습니다.

`Deploy` 워크플로(`.github/workflows/deploy.yml`)는 `pull_request`로 시작하지 않습니다. 이 저장소 `master`에 push되고 `CI`가 성공하면 `workflow_run`으로 홈서버에서 그 커밋을 다시 올립니다. `ci` 잡은 계속 GitHub 호스트 `ubuntu-latest`입니다. GitHub `environment: production`만 걸어 두었고, Actions 시크릿은 쓰지 않습니다. 배포 전에 승인을 걸고 싶으면 그 환경에 required reviewer를 추가하면 됩니다. 가드는 러너의 `python3`로 이벤트 JSON을 읽습니다. `python3`가 없으면 배포를 거부하고 기존 컨테이너는 그대로입니다.

### 서버에서 한 번만

토큰 파일은 저장소와 러너 작업 디렉터리에 두지 않습니다. `ghrunner`만 읽는 고정 경로에 둡니다.

```bash
sudo mkdir -p /opt/ghrunner/deploy
sudo chown ghrunner:ghrunner /opt/ghrunner/deploy
sudo chmod 700 /opt/ghrunner/deploy
sudo install -m 600 -o ghrunner -g ghrunner /실제/경로/.env /opt/ghrunner/deploy/.env
```

워크플로는 이 파일이 일반 파일이고, 소유자/그룹이 `ghrunner`, 모드가 `600`이며, 디렉터리가 `ghrunner` 소유이고 그룹·다른 사용자에게 쓰기가 열려 있지 않을 때만 배포합니다. 심볼릭 링크와 named ACL은 거부합니다.

`docker-compose.yml`의 `env_file`이 컨테이너 환경변수입니다. `docker compose --env-file`은 컴포즈 파일 안의 `${}` 치환용이라 토큰을 컨테이너에 넣지 못합니다. 그래서 배포 잡은 `BOT_ENV_FILE=/opt/ghrunner/deploy/.env`로 그 경로를 직접 가리킵니다. 작업 디렉터리로 복사하지 않습니다. 그래도 워크스페이스에 `.env`가 생기면 배포를 거부하고, 잡이 끝나면 그 파일을 지웁니다. 값은 로그에 찍지 않습니다. `docker inspect` 전체나 `docker compose config`도 로그에 넣지 않습니다. 둘 다 토큰이 나옵니다.

데이터 볼륨 `lostark-schoolparty-bot_bot-data`는 예전에 수동으로 복구해서 Compose가 `already exists but was not created by Compose`라고 경고하던 그 볼륨입니다. 컴포즈 파일에서 이 볼륨을 `external`과 고정 이름으로 선언해 두었으므로, Compose는 빈 볼륨을 새로 만들지 않습니다. 볼륨이 없으면 배포가 실패하고 기존 컨테이너는 그대로입니다. 이미 있으면 `docker volume create`를 다시 하지 마세요.

```bash
docker volume inspect lostark-schoolparty-bot_bot-data
```

배포 명령은 프로젝트 이름을 `-p lostark-schoolparty-bot`으로 고정합니다. 그래서 컨테이너 `schoolparty-bot`과 위 볼륨을 재사용하고, 러너 체크아웃 디렉터리 이름으로 두 번째 스택을 만들지 않습니다.

`gy`의 `~/lostark-schoolparty-bot` 클론은 자동 배포에 쓰이지 않습니다. 수동 롤백용으로만 남겨 두면 됩니다.

### 롤백

자동 배포가 켜진 뒤에는 그 클론에서 동시에 `docker compose up`을 돌리지 마세요. 같은 컨테이너를 서로 덮어씁니다.

1. `master`에서 문제 커밋을 revert하고 push합니다. `CI`가 성공하면 `Deploy` 워크플로가 이전 코드로 다시 올립니다. 요청 데이터 볼륨은 그대로입니다.
2. 워크플로를 쓸 수 없으면 `gy` 클론에서 원하는 커밋을 체크아웃한 뒤, 클론에 원래 있던 gitignore된 `.env`로 수동 실행합니다. 그 파일이 없으면 아래처럼 이번 실행에만 복사하고 바로 지웁니다.

```bash
cd ~/lostark-schoolparty-bot
git fetch origin
git checkout <되돌릴_커밋>
umask 077
sudo install -m 600 -o "$USER" -g "$USER" /opt/ghrunner/deploy/.env .env
docker compose -p lostark-schoolparty-bot up -d --build --remove-orphans
rm -f .env
```

`docker compose down -v`는 쓰지 마세요. 이 볼륨은 `external`이라 Compose가 지우지는 않지만, 롤백 절차에 넣을 이유가 없습니다. `docker volume create`로 새 볼륨을 만들면 빈 데이터가 됩니다.

### 보안

- Runner는 이 저장소 전용입니다. 다른 저장소 워크플로는 `homeserver` 라벨을 쓸 수 없습니다.
- `.github/workflows/ci.yml`의 `CI`는 `pull_request`와 `master` push에서 `ubuntu-latest`로만 돕니다. 권한은 `contents: read`이고 Actions 시크릿은 쓰지 않습니다.
- `.github/workflows/deploy.yml`의 `Deploy`는 `pull_request` 트리거가 없습니다. 이 저장소 `master` push의 `CI`가 성공하면 `workflow_run`으로 그 커밋을 배포합니다.
- 포크 브랜치 이름이 `master`여도 배포하지 않습니다. 트리거 이벤트가 `push`이고, `head_repository`가 이 저장소이며, 결론이 `success`이고, 워크플로 이름이 `CI`일 때만 잡이 스케줄됩니다. 셸이 같은 조건을 이벤트 JSON으로 다시 확인하고, 어긋나면 체크아웃 전에 거부합니다.
- 공개 저장소에서 포크 `pull_request`는 그 PR의 워크플로 파일로 잡이 스케줄됩니다. PR YAML에 `runs-on: [self-hosted, homeserver]`가 있으면 GitHub는 그 잡을 홈서버 러너에 올릴 수 있습니다. 그 YAML은 `deploy.yml`의 `if`를 실행하지 않습니다.
- 저장소를 public으로 열기 전에 홈서버 러너를 이 저장소에서 등록 해제하거나, 배포를 private 저장소의 러너로 옮기세요. Outside collaborator 승인은 실행 전에 사람을 거칩니다. 승인된 워크플로는 러너에서 그대로 실행됩니다.
- Actions 시크릿은 없습니다. 토큰은 `/opt/ghrunner/deploy/.env`에만 있습니다.
- `ghrunner`는 sudo가 없지만 `docker` 그룹입니다. 도커 소켓은 사실상 root입니다.
- 체크아웃은 `persist-credentials: false`입니다. 진행 중인 배포는 다음 push가 취소하지 않고, 끝난 뒤에 다음 배포가 이어집니다.

## 어디에 올릴까 — 2026년 8월 기준

디스코드 봇은 게이트웨이 웹소켓을 계속 붙들고 있어야 해서, **놀면 잠드는(cold start) 호스팅은 못 씁니다.** 이게 무료 티어 대부분이 탈락하는 이유입니다.

| 서비스 | 상태 | 봇 상시 구동 |
|---|---|---|
| **Oracle Cloud Always Free** | ARM 2 OCPU / 12GB, **기한 없이 무료** | ✅ 가능 — 추천 |
| Google Cloud e2-micro | 상시 무료 (US 리전 한정, 1GB RAM) | ✅ 가능 — 차선책 |
| Render 무료 | 15분 놀면 잠듦, 백그라운드 워커는 유료 | ❌ |
| Fly.io | 2024년 10월 이후 신규 계정은 무료 티어 없음 (2시간 체험) | ❌ |
| Railway | 무료 티어 폐지, $5 크레딧 체험만 | ❌ |
| Replit 무료 | 상시 구동 유료화 | ❌ |

**결론: Oracle Cloud Always Free.** 신용카드 인증은 필요하지만(본인 확인용) Always Free 자원만 쓰면 청구되지 않고, 기한 만료도 없습니다.

> ⚠️ 2026년 6월 15일부터 ARM 무료 한도가 4 OCPU/24GB → **2 OCPU/12GB로 절반이 됐습니다.** 봇 하나 돌리는 데는 여전히 차고 넘칩니다(1 OCPU / 6GB면 충분).

---

## Oracle Cloud 세팅 (약 30분)

### 1. 계정 만들기

1. https://www.oracle.com/kr/cloud/free/ 에서 가입
2. **홈 리전을 반드시 `South Korea Central (Chuncheon)` 또는 `South Korea North (Seoul)`로** — 나중에 변경 불가하고, 무료 자원은 홈 리전에만 생깁니다
3. 신용카드 등록 (체크카드·선불카드는 거부됩니다. 인증용 1달러 정도가 임시 승인됐다 취소됩니다)

### 2. VM 만들기

Compute → Instances → **Create instance**

| 항목 | 값 |
|---|---|
| Image | Canonical Ubuntu 24.04 |
| Shape | **Ampere / VM.Standard.A1.Flex** |
| OCPU / Memory | **1 OCPU / 6GB** (한도 절반만 써서 여유를 남깁니다) |
| SSH key | "Save private key"로 `.key` 파일 다운로드 — 잃어버리면 접속 불가 |

> `Out of capacity` 에러가 자주 납니다. Oracle 무료 ARM은 인기가 많아 재고가 자주 없어요.
> 리전 내 다른 **가용성 도메인(AD-1/2/3)**을 바꿔가며 시도하거나, 몇 시간 뒤 다시 해보세요.

### 3. 접속

```bash
chmod 400 ~/Downloads/받은키.key
ssh -i ~/Downloads/받은키.key ubuntu@<VM_공인_IP>
```

> 봇은 외부 요청을 받지 않고 디스코드로 나가기만 하므로 **방화벽 포트를 열 필요가 없습니다.** 기본 상태 그대로 두세요.

### 4. 봇 올리기

```bash
# 도커 설치
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker $USER && newgrp docker

# 코드 올리기 (깃허브에 올렸다면)
git clone <내_저장소_주소> lostark-schoolparty-bot
cd lostark-schoolparty-bot

# 설정
cp .env.example .env
nano .env          # DISCORD_TOKEN 채우고 Ctrl+O, Enter, Ctrl+X

# 데이터 볼륨은 external 이라 Compose가 만들지 않습니다.
# 홈서버에 lostark-schoolparty-bot_bot-data 가 이미 있으면 이 create 는 하지 마세요.
docker volume create lostark-schoolparty-bot_bot-data

# 실행. -p 는 볼륨·컨테이너를 기존 스택 이름에 고정합니다.
docker compose -p lostark-schoolparty-bot up -d --build
```

깃허브를 안 쓴다면 로컬에서 통째로 복사해도 됩니다:

```bash
scp -i 키파일.key -r lostark-schoolparty-bot ubuntu@<IP>:~/
```

### 5. 확인

```bash
docker compose logs -f          # 로그 실시간 보기 (Ctrl+C로 나가기)
docker compose ps               # 상태 확인
```

`슬래시 커맨드 N개 동기화 완료` 와 `... 로 로그인했습니다` 가 뜨면 성공입니다.

`restart: unless-stopped` 덕분에 **VM이 재부팅돼도, 봇이 크래시해도 자동으로 다시 뜹니다.** 별도 설정 불필요.

---

## ⚠️ 가장 중요한 함정: 유휴 인스턴스 회수

Oracle은 **무료 계정의 놀고 있는 인스턴스를 회수(삭제)합니다.** 기준은 7일 동안 아래를 **모두** 만족할 때:

- CPU 사용률(95 백분위) 15% 미만
- 네트워크 사용률 15% 미만
- 메모리 사용률 15% 미만 *(ARM A1 shape에만 적용)*

디스코드 봇은 CPU 1%, 메모리 몇백 MB라서 **정확히 이 조건에 걸립니다.** 어느 날 갑자기 봇이 사라질 수 있어요.

### 해결법 (딱 하나만 하면 됩니다)

**계정을 Pay As You Go(종량제)로 업그레이드하세요.**

- Oracle 콘솔 우측 상단 → **Upgrade to Pay As You Go**
- 업그레이드해도 **Always Free 한도(2 OCPU/12GB) 안에서만 쓰면 청구액은 0원**입니다
- 유휴 회수 정책이 **적용되지 않습니다**

CPU를 억지로 태우는 `LookBusy` 같은 꼼수도 있지만, 전기와 자원을 낭비하고 언제 막힐지 모릅니다. PAYG 업그레이드가 Oracle이 직접 안내하는 정식 해법입니다.

> 업그레이드 후에도 한도를 넘는 자원을 만들면 **실제로 과금됩니다.** VM을 추가로 만들지 마세요.
> 걱정되면 Billing → **Budgets**에서 1달러 알림을 걸어두면 안심입니다.

---

## 운영 명령어 모음

```bash
# 코드 수정 후 반영 (예: raids.py에 신규 레이드 추가)
git pull && docker compose -p lostark-schoolparty-bot up -d --build

# 재시작 / 정지
docker compose restart
docker compose down

# 로그 (최근 100줄)
docker compose logs --tail=100

# 요청 데이터 백업 — 볼륨에 들어있어서 컨테이너를 지워도 남습니다
docker compose cp bot:/data/requests.json ./requests-backup.json
```

## 도커 없이 돌리고 싶다면

`deploy/schoolparty-bot.service` (systemd) 파일을 넣어뒀습니다.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
sudo cp deploy/schoolparty-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now schoolparty-bot

systemctl status schoolparty-bot      # 상태
journalctl -u schoolparty-bot -f      # 로그
```

경로가 `/home/ubuntu/lostark-schoolparty-bot` 기준이라, 다른 곳에 뒀다면 서비스 파일 안의 경로를 고쳐주세요.

## 차선책: Google Cloud e2-micro

Oracle ARM 재고가 계속 없다면 GCP의 상시 무료 `e2-micro`(1GB RAM)도 됩니다. 단 **US 리전(us-west1/us-central1/us-east1) 한정**이라 한국에서 SSH 접속 시 좀 느립니다. 봇 동작 자체는 디스코드 서버와 통신하는 거라 체감 차이는 거의 없습니다.

### 부팅 이미지(OS)

Always Free 조건은 **인스턴스 타입(e2-micro)·리전(위 3곳 중 하나)·디스크(표준 영구 디스크 30GB)**에만 걸리고, **OS/부팅 이미지 자체는 무엇을 골라도 무료 여부와 무관**합니다. 위 Oracle 단계와 명령어를 그대로 재사용할 수 있게 **Ubuntu 24.04 LTS**로 통일하는 걸 추천합니다.

콘솔에서: Compute Engine → VM instances → **Create instance** → Boot disk → CHANGE → Operating system: **Ubuntu** / Version: **Ubuntu 24.04 LTS (x86/64)**

또는 `gcloud` CLI로:

```bash
gcloud compute instances create schoolparty-bot \
  --zone=us-central1-a \
  --machine-type=e2-micro \
  --image-family=ubuntu-2404-lts-amd64 \
  --image-project=ubuntu-os-cloud \
  --boot-disk-size=30GB \
  --boot-disk-type=pd-standard
```

> ⚠️ **디스크 타입을 꼭 `pd-standard`(표준 영구 디스크)로 지정하세요.** 콘솔에서 인스턴스를 만들면 기본값이 무료 대상이 아닌 **Balanced 영구 디스크**로 잡혀있는 경우가 있어서, 모르고 그대로 만들면 매달 청구될 수 있습니다. 콘솔에서 만들 때는 Boot disk 설정에서 디스크 종류를 **Standard persistent disk**로 직접 바꿔주세요.

VM이 만들어진 뒤 배포 과정(도커 설치 → 코드 올리기 → `.env` 채우기 → 볼륨 생성 → `docker compose -p lostark-schoolparty-bot up -d --build`)은 위 Oracle 4번 단계와 같습니다.

## 보안 체크리스트

- [ ] `.env`는 절대 깃허브에 커밋하지 않기 (`.gitignore`에 이미 넣어뒀습니다)
- [ ] 홈서버 토큰 파일은 `/opt/ghrunner/deploy/.env`, 소유자 `ghrunner`, 모드 `600`
- [ ] 토큰이 노출됐다면 즉시 디스코드 개발자 포털에서 **Reset Token**
- [ ] SSH 키 파일 잘 보관하기
- [ ] `sudo apt update && sudo apt upgrade` 가끔 실행
- [ ] 홈서버 러너는 이 저장소만, `ghrunner`의 `docker` 그룹은 root와 같이 취급
- [ ] 저장소를 public으로 바꾸기 전에 홈서버 러너가 포크 `pull_request`의 `runs-on`을 받지 않게 등록을 옮긴다
