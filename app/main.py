"""Smart Campus IoT — FastAPI 진입점.

FastAPI 앱 하나가 REST API · SSE · 대시보드(정적 파일)를 같은 포트(8000)로 내보낸다 → CORS 불필요.
API 라우터를 먼저 등록하고, 정적 파일은 맨 마지막에 "/" 로 mount 한다.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

from routers import api, health  # noqa: E402  (로깅 설정 뒤에 불러 기동 로그가 보이게)
from runtime import bridge, broadcaster, engine  # noqa: E402

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    broadcaster.attach(asyncio.get_running_loop())
    engine.start()
    bridge.start()
    log.info("기동: broker=%s:%s user=%s prefix=%s db=%s", config.MQTT_HOST, config.MQTT_PORT,
             config.MQTT_USER or "-", config.MQTT_TOPIC_PREFIX, config.DB_PATH)
    yield
    bridge.stop()
    engine.stop()


app = FastAPI(title="Smart Campus IoT", lifespan=lifespan)
app.include_router(health.router, prefix=API_PREFIX)
app.include_router(api.router, prefix=API_PREFIX)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
