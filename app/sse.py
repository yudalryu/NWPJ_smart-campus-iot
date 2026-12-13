"""SSE 브로드캐스터 — 처리 스레드에서 만든 이벤트를 접속한 브라우저마다 나눠 준다.

다른 스레드에서 asyncio 큐에 직접 넣으면 안 된다 → loop.call_soon_threadsafe 로 이벤트 루프에 넘긴다.
느린 클라이언트 하나 때문에 전체가 막히지 않도록 클라이언트마다 큐 크기를 제한하고, 넘치면 그 클라이언트 몫만 버린다.
"""
import asyncio
import json
import logging

log = logging.getLogger("sse")

PING_S = 15          # 아무 이벤트가 없어도 이 간격으로 주석 줄을 보내 연결을 유지한다
CLIENT_QUEUE = 5000


class Broadcaster:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()
        self.dropped = 0

    def attach(self, loop):
        self.loop = loop

    def publish(self, event: str, data: dict):
        """어느 스레드에서 불러도 안전하다."""
        if self.loop is None or not self.clients:
            return
        # data: 뒤에 빈 줄 하나가 있어야 이벤트 하나가 끝난다
        text = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"
        try:
            self.loop.call_soon_threadsafe(self._fanout, text)
        except RuntimeError:        # 종료 중 루프가 닫힌 경우
            pass

    def _fanout(self, text: str):
        for q in list(self.clients):
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:
                self.dropped += 1

    async def stream(self, request):
        q: asyncio.Queue = asyncio.Queue(maxsize=CLIENT_QUEUE)
        self.clients.add(q)
        log.info("SSE 접속 (%d명)", len(self.clients))
        try:
            yield "retry: 3000\n\n"            # 끊기면 브라우저가 3초 뒤 다시 붙는다
            while True:
                if await request.is_disconnected():
                    break
                try:
                    yield await asyncio.wait_for(q.get(), timeout=PING_S)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self.clients.discard(q)
            log.info("SSE 종료 (%d명)", len(self.clients))
