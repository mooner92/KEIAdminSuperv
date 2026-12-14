"""kure_client.py — data05 조회 API 클라이언트. 규정 조회(행정 지식 베이스 adminkb) + 기록물 검색·열람.

왜(2026-10-22): 검색 제공자를 legacy(104 로컬 KURE-v1 Chroma)와 kurev2(data05 API) 중에서
고를 수 있게 한다(`RAG_SEARCH_PROVIDER`, 기본 legacy). 이 모듈은 HTTP만 맡고, 결과를 호롱 근거
형식으로 바꾸는 일은 `kure_provider.py`가 한다.
2026-12-13: data05의 옛 KURE API(`/v1/regs/*`)가 12-11에 내려가고 같은 주소에 행정 지식 베이스(adminkb)가
떴다 — 규정 경로를 새 경로(`/v1/search`·`/v1/article`·`/v1/toc`·`/v1/docs`·`/v1/unit`, 살아 있나 `/healthz`)로 바꿨다.

⛔ 키: 파일(`KURE_API_KEY_FILE`)에서 읽어 **요청 헤더에만** 넣는다. 로그·예외 메시지·repr에 넣지 않는다.
   키 파일이 그룹·기타 사용자에게 열려 있으면(600보다 넓으면) 쓰지 않는다.
⛔ TLS: 사설 CA(`KURE_CA_FILE`)로 **검증을 켠 채** 호출한다. 검증을 끄는 설정은 두지 않는다.
⛔ 경로 허용 목록(메서드+경로 정확히): 규정 `GET /healthz`·`POST /v1/search`·`GET /v1/article`·`GET /v1/toc`·
   `GET /v1/docs`·`GET /v1/unit` + 기록물 `POST /v1/records/search`·`GET /v1/records/doc`(2026-11-13 사용자 결정,
   docs/75 §15 — 새 서버에는 없어 404) + 통합 지식 `GET /v1/card`·`GET /v1/page`·`GET /v1/playbook`(2026-12-14 사용자 결정
   "새 MCP 활용", docs/75 §17 — MCP `/mcp`와 같은 지식을 구조화된 JSON으로). `/mcp`·`/v1/metrics`·`.`/`..` 경로 조각은 막는다.
⛔ 규정 검색(`search`)은 `kind="docs"`만 보낸다. 정리 카드·규칙 후보(모델이 정리한 담당자 확인 전 자료)는 `kb_search`로만 받고,
   호출부(kure_kb.py)가 '담당자 확인 전'으로 표시해 원문 근거와 섞이지 않게 한다.
⛔ 기록물 장애는 규정 호출을 막지 않는다 — 냉각(일시 차단)을 경로 묶음(regs·records)별로 따로 둔다.
⛔ 프록시 무시(trust_env=False): data05는 사내망 직결 대상이다.
"""
from __future__ import annotations

import os
import re
import ssl
import stat
import threading
import time
import urllib.parse

import httpx

BASE = os.environ.get("KURE_BASE", "https://192.168.1.105:8771").rstrip("/")
CA_FILE = os.environ.get("KURE_CA_FILE", os.path.expanduser("~/.config/horong-kure/kure-ca.crt"))
KEY_FILE = os.environ.get("KURE_API_KEY_FILE", os.path.expanduser("~/.config/horong-kure/kure_horong.key"))
TIMEOUT = float(os.environ.get("KURE_TIMEOUT", "45"))       # 새 서버는 GPU 대기열이 없지만 상한은 그대로 둔다
RETRIES = int(os.environ.get("KURE_RETRIES", "2"))          # 429·503만 재시도(새 서버는 대기열이 없어 거의 안 나옴)
MAX_RETRY_AFTER = 10.0
# 연결 실패·5xx 뒤에는 이 시간 동안 호출하지 않고 바로 legacy로 강등한다(요청마다 시간 초과를 기다리지 않게).
COOLDOWN = float(os.environ.get("KURE_COOLDOWN", "60"))

_ALLOWED_EXACT = {
    ("GET", "/healthz"),                                         # 살아 있나(키 없이)
    ("POST", "/v1/search"), ("GET", "/v1/article"), ("GET", "/v1/toc"),
    ("GET", "/v1/docs"), ("GET", "/v1/unit"),                    # 규정 조회
    ("POST", "/v1/records/search"), ("GET", "/v1/records/doc"),  # 기록물 — 정확히 이 둘만
    ("GET", "/v1/card"), ("GET", "/v1/page"), ("GET", "/v1/playbook"),   # 통합 지식(정리 카드·대표 페이지·플레이북)
}
CARD_ID = re.compile(r"c\d{1,7}")
PAGE_ID = re.compile(r"p\d{1,6}")
UNIT_ID = re.compile(r"d:[0-9A-Za-z_-]{1,64}#\d{1,6}")   # 에이전트 입력 검사용(kure_kb)
DOC_KINDS = ("규정", "상위법령", "업무가이드", "대외업무", "시스템설명", "용어집")   # /v1/search doc_kinds 허용값
_DOT_SEG = re.compile(r"(^|/)\.{1,2}(/|$)|%2e", re.I)


def path_allowed(method: str, path: str) -> bool:
    """허용 목록 판정(요청 전). 메서드+경로가 정확히 맞아야 하고, 점 경로 조각·쿼리 문자열은 어디서든 거부."""
    if _DOT_SEG.search(path) or "?" in path or "#" in path:
        return False
    return (method.upper(), path) in _ALLOWED_EXACT


def _lane(path: str) -> str:
    if path.startswith("/v1/records/"):
        return "records"
    return "kb" if path in ("/v1/card", "/v1/page", "/v1/playbook") else "regs"


class KureError(Exception):
    """data05 호출 실패. 메시지에는 상태 코드·error(새 서버는 한국어 문장 하나)만 담는다(본문·키 없음).

    kind — 호출자가 다르게 다뤄야 하는 종류:
      auth        401·403(키 없음·불일치·권한 밖) — 일시 장애가 아니라 **설정·권한 오류**. 정상처럼 숨기지 않는다.
      unavailable 429·5xx(대기열·기동 중·서버 오류) — 일시 장애(냉각 후 재시도)
      connect     접속·TLS·시간 초과 — 일시 장애(냉각 후 재시도)
      config      키·CA 파일 없음·권한 600 초과·허용 밖 경로 — 설정 오류
      cooldown    직전 장애로 냉각 중(호출하지 않음)
      http        그 밖의 HTTP 오류(400·404·409 등)"""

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
        self._down = {"regs": 0.0, "records": 0.0, "kb": 0.0}   # 냉각 끝 시각 — 경로 묶음별(기록물·카드 장애가 규정을 막지 않게)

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

    def available(self, lane: str = "regs") -> bool:
        return time.monotonic() >= self._down.get(lane, 0.0)

    def _cool(self, lane: str):
        self._down[lane] = time.monotonic() + COOLDOWN

    # ── 호출 ──
    def _request(self, method: str, path: str, *, params=None, json=None, auth: bool = True,
                 ok=(200,)) -> tuple[int, dict]:
        if not path_allowed(method, path):
            raise KureError("허용되지 않은 경로(규정 조회·통합 지식·기록물 전용 클라이언트)", kind="config")
        lane = _lane(path)
        if not self.available(lane):
            raise KureError("data05 일시 차단(직전 실패 후 대기 중)", kind="cooldown")
        c = self._http()
        headers = {"X-API-Key": self._key} if auth else {}
        for attempt in range(RETRIES + 1):
            try:
                r = c.request(method, path, params=params, json=json, headers=headers)
            except httpx.HTTPError as e:   # 연결·TLS·시간 초과 — 재시도 없이 강등
                self._cool(lane)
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
                self._cool(lane)
            info = {k: str(body.get(k))[:120] for k in ("error", "reason", "required_scope")
                    if isinstance(body, dict) and body.get(k)}
            raise KureError(f"HTTP {r.status_code} {info}", status=r.status_code, body=body)
        return r.status_code, body

    def health(self) -> dict:
        """GET /healthz(키 없이) — {"ok": true, "units": …}."""
        return self._request("GET", "/healthz", auth=False)[1]

    # ── 규정 조회(adminkb) ──
    def search(self, q: str, limit: int = 10, doc_kinds=None) -> dict:
        """POST /v1/search — 문서 단락(units)만(kind="docs"). doc_kinds는 DOC_KINDS 안의 값만 보낸다(없으면 전체)."""
        payload = {"q": (q or "")[:2000], "kind": "docs", "limit": max(1, min(int(limit), 20))}
        kinds = [k for k in (doc_kinds or []) if k in DOC_KINDS]
        if kinds:
            payload["doc_kinds"] = kinds
        return self._request("POST", "/v1/search", json=payload)[1]

    # ── 통합 지식(정리 카드·규칙 후보·대표 페이지·플레이북) — 2026-12-14, 호출부는 kure_kb.py ──
    def kb_search(self, q: str, limit: int = 3) -> dict:
        """POST /v1/search kind="all" — {cards, rules, units}. 카드·후보는 담당자 확인 전 자료다(호출부가 표시)."""
        payload = {"q": (q or "")[:2000], "kind": "all", "limit": max(1, min(int(limit), 10))}
        return self._request("POST", "/v1/search", json=payload)[1]

    def card(self, card_id: str) -> tuple[int, dict]:
        """GET /v1/card?id=c123 — 형식이 다르면 요청하지 않는다(400 꼴로 돌려줌)."""
        if not CARD_ID.fullmatch(card_id or ""):
            return 400, {"error": "카드 id 형식이 아닙니다(c숫자)"}
        return self._lookup("/v1/card", {"id": card_id})

    def page(self, page_id: str) -> tuple[int, dict]:
        """GET /v1/page?id=p12 — 대표 페이지 한 장."""
        if not PAGE_ID.fullmatch(page_id or ""):
            return 400, {"error": "페이지 id 형식이 아닙니다(p숫자)"}
        return self._lookup("/v1/page", {"id": page_id})

    def playbook(self, task: str) -> tuple[int, dict]:
        """GET /v1/playbook?task= — 하려는 일(국내출장 정산 등)에 볼 것 묶음."""
        task = (task or "").strip()[:200]
        if not task:
            return 400, {"error": "할 일이 비어 있습니다"}
        return self._lookup("/v1/playbook", {"task": task})

    def docs(self, q: str | None = None, kind: str | None = None) -> dict:
        """GET /v1/docs?q=&kind= — 둘 다 없으면 전체 문서 목록."""
        params = {k: v for k, v in (("q", (q or "")[:100]), ("kind", kind)) if v}
        return self._request("GET", "/v1/docs", params=params or None)[1]

    def toc(self, doc: str) -> tuple[int, dict]:
        """GET /v1/toc?doc= — 없는 문서 404·이름이 여럿 409도 (상태, 본문)으로 돌려준다."""
        return self._lookup("/v1/toc", {"doc": doc})

    def article(self, doc: str, ref: str) -> tuple[int, dict]:
        """GET /v1/article?doc=&ref= — 없는 문서·조문 404, 이름이 여럿 409도 (상태, 본문)으로 돌려준다."""
        return self._lookup("/v1/article", {"doc": doc, "ref": ref})

    def unit(self, unit_id: str) -> tuple[int, dict]:
        """GET /v1/unit?id= — 단락 전문(text)·앞뒤 단락 id. 없는 단락은 (404, 본문)."""
        return self._lookup("/v1/unit", {"id": unit_id})

    def _lookup(self, path: str, params: dict) -> tuple[int, dict]:
        try:
            return self._request("GET", path, params=params)
        except KureError as e:
            if e.status in (404, 409) and isinstance(e.body, dict) and e.body.get("error"):
                return e.status, e.body
            raise

    # ── 기록물(records:read) — 2026-11-13. 호출부는 kure_records.py(켜기/끄기·형식·통계) ──
    def records_search(self, query: str, k: int = 5, exact: bool = False, date_from: str | None = None,
                       date_to: str | None = None, gubun: str | None = None, dept: str | None = None) -> dict:
        """POST /v1/records/search. 호롱은 k≤5(GPU 대기열 공유). 날짜는 YYYYMMDD만, 구분은 생산|접수만 보낸다."""
        payload = {"query": (query or "")[:2000], "k": max(1, min(int(k), 5)), "exact": bool(exact), "rerank": True}
        for key, v in (("date_from", date_from), ("date_to", date_to)):
            if v and re.fullmatch(r"\d{8}", str(v)):
                payload[key] = str(v)
        if gubun in ("생산", "접수"):
            payload["gubun"] = gubun
        if dept:
            payload["dept"] = str(dept)[:50]
        return self._request("POST", "/v1/records/search", json=payload)[1]

    def records_doc(self, doc_id: str, annotation: bool = False) -> tuple[int, dict]:
        """GET /v1/records/doc?id=…(doc_id의 '|'는 %7C로 인코딩). 없는 ID는 404 doc_not_found — (404, body)로 돌려준다."""
        params = {"id": doc_id, "annotation": "true" if annotation else "false"}
        try:
            return self._request("GET", "/v1/records/doc", params=params)
        except KureError as e:
            if e.status == 404 and isinstance(e.body, dict) and e.body.get("error") == "doc_not_found":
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
