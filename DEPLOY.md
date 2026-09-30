# 무료로 24시간 돌리기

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

# 실행
docker compose up -d --build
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
git pull && docker compose up -d --build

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

VM이 만들어진 뒤 배포 과정(도커 설치 → 코드 올리기 → `.env` 채우기 → `docker compose up -d --build`)은 위 Oracle 4번 단계와 완전히 동일합니다.

## 보안 체크리스트

- [ ] `.env`는 절대 깃허브에 커밋하지 않기 (`.gitignore`에 이미 넣어뒀습니다)
- [ ] 토큰이 노출됐다면 즉시 디스코드 개발자 포털에서 **Reset Token**
- [ ] SSH 키 파일 잘 보관하기
- [ ] `sudo apt update && sudo apt upgrade` 가끔 실행
