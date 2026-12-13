"""MQTT 브리지 — bridge 계정으로 브로커에 붙어 내 prefix 전체를 구독한다.

AI 가 자주 틀리는 곳(안내서 10절)을 피한다:
  - paho 2.x: CallbackAPIVersion.VERSION2 를 명시한다.
  - 구독은 on_connect 안에서 한다 → 브로커가 재시작돼 다시 붙어도 구독이 살아난다.
  - 콜백은 paho 네트워크 스레드에서 돈다. 여기서는 받은 시각만 찍어 처리 큐에 넘기고 바로 돌아온다.
"""
import logging
import uuid

import paho.mqtt.client as mqtt

import config

log = logging.getLogger("mqtt")


class Bridge:
    def __init__(self, on_message):
        self.on_message_cb = on_message
        self.connected = False
        self.connects = 0
        # client_id 가 겹치면 브로커가 이전 연결을 끊는다 (clash) → 실행마다 고유하게
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"bridge-app-{uuid.uuid4().hex[:8]}", clean_session=True)
        if config.MQTT_USER:
            self.client.username_pw_set(config.MQTT_USER, config.MQTT_PW)
        self.client.reconnect_delay_set(min_delay=1, max_delay=5)
        self.client.max_queued_messages_set(1000)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self):
        # connect_async + loop_start: 브로커가 아직 안 떠 있어도 백그라운드에서 계속 재시도한다
        self.client.connect_async(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
        self.client.loop_start()

    def stop(self):
        try:
            self.client.disconnect()
        finally:
            self.client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("브로커 접속 거부: %s (계정 · 비밀번호 · ACL 확인)", reason_code)
            return
        self.connected = True
        self.connects += 1
        topic = f"{config.MQTT_TOPIC_PREFIX}/#"
        client.subscribe(topic, qos=1)
        log.info("브로커 접속 (%d번째), 구독 %s", self.connects, topic)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected = False
        log.warning("브로커 연결 끊김: %s — 자동 재접속 대기", reason_code)

    def _on_message(self, client, userdata, msg):
        self.on_message_cb(msg.topic, msg.payload)

    def publish(self, topic: str, payload: str, qos: int = 1) -> bool:
        info = self.client.publish(topic, payload, qos=qos)
        return info.rc == mqtt.MQTT_ERR_SUCCESS
