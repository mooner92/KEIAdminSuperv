"""kure_client.py — data05 KURE 규정 API(v1) 클라이언트. **규정 조회 전용**(scope `regs:read`).

왜(2026-10-22): 검색 제공자를 legacy(104 로컬 KURE-v1 Chroma)와 kurev2(data05 KURE-v2 API) 중에서
고를 수 있게 한다(`RAG_SEARCH_PROVIDER`, 기본 legacy). 이 모듈은 HTTP만 맡고, 결과를 호롱 근거
형식으로 바꾸는 일은 `kure_provider.py`가 한다.

⛔ 키: 파일(`KURE_API_KEY_FILE`)에서 읽어 **요청 헤더에만** 넣는다. 로그·예외 메시지·repr에 넣지 않는다.
   키 파일이 그룹·기타 사용자에게 열려 있으면(600보다 넓으면) 쓰지 않는다.
⛔ TLS: 사설 CA(`KURE_CA_FILE`)로 **검증을 켠 채** 호출한다. 검증을 끄는 설정은 두지 않는다.
⛔ 경로 허용 목록: `/v1/health`와 `/v1/regs/*`만. 기록물(records) 등 다른 경로는 이 클라이언트로 부를 수 없다.
⛔ 프록시 무시(trust_env=False): data05는 사내망 직결 대상이다.
"""
from __future__ import annotations

import os
import ssl
import stat
import threading
import time
import urllib.parse

import httpx

BASE = os.environ.get("KURE_BASE", "https://192.168.1.105:8771").rstrip("/")
CA_FILE = os.environ.get("KURE_CA_FILE", os.path.expanduser("~/.config/horong-kure/kure-ca.crt"))
KEY_FILE = os.environ.get("KURE_API_KEY_FILE", os.path.expanduser("~/.config/horong-kure/kure_horong.key"))
TIMEOUT = float(os.environ.get("KURE_TIMEOUT", "45"))       # 검색은 GPU 대기열(최대 30초)을 거친다
RETRIES = int(os.environ.get("KURE_RETRIES", "2"))          # 429·503(대기열)만 재시도 — 문서 권장 2~3회
MAX_RETRY_AFTER = 10.0
# 연결 실패·5xx 뒤에는 이 시간 동안 호출하지 않고 바로 legacy로 강등한다(요청마다 시간 초과를 기다리지 않게).
COOLDOWN = float(os.environ.get("KURE_COOLDOWN", "60"))

_ALLOWED = ("/v1/health", "/v1/regs/")


class KureError(Exception):
    """data05 호출 실패. 메시지에는 상태 코드·error·reason만 담는다(본문·키 없음).

    kind — 호출자가 다르게 다뤄야 하는 종류:
      auth        401·403(키 없음·불일치·권한 밖) — 일시 장애가 아니라 **설정·권한 오류**. 정상처럼 숨기지 않는다.
      unavailable 429·5xx(대기열·기동 중·서버 오류) — 일시 장애(냉각 후 재시도)
      connect     접속·TLS·시간 초과 — 일시 장애(냉각 후 재시도)
      config      키·CA 파일 없음·권한 600 초과·허용 밖 경로 — 설정 오류
      cooldown    직전 장애로 냉각 중(호출하지 않음)
      http        그 밖의 HTTP 오류(404·422 등)"""

    def __init__(self, msg: str, status: int | None = None, body: dict | None = None, kind: str = ""):
        super().__init__(msg)
        self.status = status
        self.body = body or {}
        self.kind = kind or ("auth" if status in (401, 403) else
                             "unavailable" if (status == 429 or (status or 0) >= 500) else
                             "http" if status else "config")


class KureClient:
    def __init__(self, base: str = BASE, ca_file: str = CA_FILE, key_file: str = KEY_FILE,
                 timeout: float = TIMEOUT):
        self.base, self.ca_file, self.key_file, self.timeout = base, ca_file, key_file, timeout
        self._client: httpx.Client | None = None
        self._key: str | None = None
        self._lock = threading.Lock()
        self._down_until = 0.0

    def __repr__(self) -> str:   # 키를 담지 않는다
        return f"KureClient(base={self.base!r})"

    # ── 준비 ──
    def _load_key(self) -> str:
        st = os.stat(self.key_file)
        if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise KureError("키 파일 권한이 600보다 넓어 사용하지 않습니다", kind="config")
        with open(self.key_file, encoding="utf-8") as f:
            key = f.read().strip()
        if not key:
            raise KureError("키 파일이 비어 있습니다", kind="config")
        return key

    def _http(self) -> httpx.Client:
        if self._client is None:
            with self._lock:
                if self._client is None:
                    if not os.path.isfile(self.ca_file):
                        raise KureError("CA 파일 없음", kind="config")
                    self._key = self._load_key()
                    ctx = ssl.create_default_context(cafile=self.ca_file)   # 검증 켬(끄는 경로 없음)
                    self._client = httpx.Client(base_url=self.base, verify=ctx, timeout=self.timeout,
                                                trust_env=False)
        return self._client

    def available(self) -> bool:
        return time.monotonic() >= self._down_until

    # ── 호출 ──
    def _request(self, method: str, path: str, *, params=None, json=None, auth: bool = True,
                 ok=(200,)) -> tuple[int, dict]:
        if not path.startswith(_ALLOWED):
            raise KureError("허용되지 않은 경로(규정 조회 전용 클라이언트)", kind="config")
        if not self.available():
            raise KureError("data05 일시 차단(직전 실패 후 대기 중)", kind="cooldown")
        c = self._http()
        headers = {"X-API-Key": self._key} if auth else {}
        for attempt in range(RETRIES + 1):
            try:
                r = c.request(method, path, params=params, json=json, headers=headers)
            except httpx.HTTPError as e:   # 연결·TLS·시간 초과 — 재시도 없이 강등
                self._down_until = time.monotonic() + COOLDOWN
                raise KureError(f"접속 실패({type(e).__name__})", kind="connect") from None
            if r.status_code in (429, 503) and attempt < RETRIES:
                try:
                    wait = float(r.headers.get("Retry-After", "5"))
                except ValueError:
                    wait = 5.0
                time.sleep(min(max(wait, 1.0), MAX_RETRY_AFTER))
                continue
            break
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code not in ok:
            if r.status_code >= 500:
                self._down_until = time.monotonic() + COOLDOWN
            info = {k: body.get(k) for k in ("error", "reason", "required_scope")
                    if isinstance(body, dict) and body.get(k)}
            raise KureError(f"HTTP {r.status_code} {info}", status=r.status_code, body=body)
        return r.status_code, body

    def health(self) -> dict:
        return self._request("GET", "/v1/health", auth=False)[1]

    def regs_search(self, query: str, k: int = 15, mode: str = "flat", doc_types=None,
                    include_hidden: bool = False) -> dict:
        payload = {"query": query[:2000], "k": max(1, min(int(k), 20)), "mode": mode,
                   "doc_types": doc_types, "include_hidden": bool(include_hidden)}
        return self._request("POST", "/v1/regs/search", json=payload)[1]

    def regs_docs(self, q: str | None = None, doc_type: str | None = None) -> dict:
        params = {k: v for k, v in (("q", (q or "")[:100]), ("doc_type", doc_type)) if v}
        return self._request("GET", "/v1/regs/docs", params=params or None)[1]

    def regs_toc(self, doc_id: str) -> dict:
        return self._request("GET", f"/v1/regs/docs/{urllib.parse.quote(doc_id, safe='')}/toc")[1]

    def regs_article(self, doc_id: str, ref: str) -> tuple[int, dict]:
        """조문 열람. 없는 조문은 404지만 본문 구조가 같다(found:false) — 둘 다 돌려준다."""
        path = (f"/v1/regs/docs/{urllib.parse.quote(doc_id, safe='')}"
                f"/articles/{urllib.parse.quote(ref, safe='')}")
        try:
            return self._request("GET", path)
        except KureError as e:
            if e.status == 404 and isinstance(e.body, dict) and "found" in e.body:
                return 404, e.body
            raise


_default: KureClient | None = None
_default_lock = threading.Lock()


def client() -> KureClient:
    global _default
    if _default is None:
        with _default_lock:
            if _default is None:
                _default = KureClient()
    return _default
