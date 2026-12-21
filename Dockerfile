# ARM64(Oracle Ampere A1) / x86_64 양쪽에서 그대로 빌드됩니다.
FROM python:3.12-slim

# 파이썬 로그가 버퍼에 갇히지 않고 바로 나오도록 (docker logs / journalctl에서 실시간 확인용)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Seoul

WORKDIR /app

# 음성 채널 TTS 재생에 ffmpeg가 필요합니다. non-root 사용자로 바꾸기 전에 설치합니다.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# 의존성을 먼저 복사해서 캐시를 살립니다 (코드만 고쳤을 때 재설치 안 함)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./
COPY assets ./assets

# 요청 데이터는 볼륨으로 빼서 컨테이너를 지워도 남도록 합니다.
ENV DATA_FILE=/data/requests.json
VOLUME ["/data"]

# root로 돌리지 않기
RUN useradd --create-home --uid 10001 bot \
    && mkdir -p /data \
    && chown -R bot:bot /app /data
USER bot

CMD ["python", "-u", "bot.py"]
