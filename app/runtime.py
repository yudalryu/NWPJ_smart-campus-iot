"""앱 전체에서 하나씩만 쓰는 객체들 (저장소 · SSE · 처리 엔진 · MQTT 브리지)."""
import config
from engine import Engine
from mqtt_client import Bridge
from sse import Broadcaster
from store import Store

store = Store(config.DB_PATH)
broadcaster = Broadcaster()
engine = Engine(store, broadcaster)
bridge = Bridge(engine.submit)
engine.bridge = bridge
