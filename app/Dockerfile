FROM python:3.12-slim

WORKDIR /app

# 의존성 먼저 설치 — 소스만 바뀌면 이 레이어는 캐시를 재사용한다
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

# 0.0.0.0 으로 bind 해야 컨테이너 밖(호스트 포트 8000)에서 접속할 수 있다
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
