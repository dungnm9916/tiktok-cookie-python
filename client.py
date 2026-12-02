"""Read-only TikTok Shop client. User authentication input: sessionid_ss only."""
from __future__ import annotations
import copy
import base64
import datetime as dt
from http.cookies import SimpleCookie
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote
from typing import Any, Callable
import httpx

STATUSES = {"unused": 1, "used": 2, "expired": 3}
ORDER_LIST = "/api/v1/trade/bff/order_list/get"
ORDER_DETAIL = "/api/v1/trade/bff/order_detail/get"
VOUCHER_LIST = "/api/v1/promotion/voucher/list"
ADDRESS_LIST = "/api/v1/shop/shipping_address/get"

def parse_session_cookie(value: str) -> str:
    value = value.strip()
    if "\r" in value or "\n" in value:
        raise ValueError("Cookie không được chứa ký tự xuống dòng.")
    if re.fullmatch(r"[a-fA-F0-9]{32}", value):
        return value
    if value.lower().startswith("cookie:"):
        value = value.split(":", 1)[1].strip()
    jar = SimpleCookie()
    try:
        jar.load(value)
    except Exception:
        raise ValueError("Cookie không hợp lệ.") from None
    sid = jar["sessionid_ss"].value if "sessionid_ss" in jar else ""
    if not re.fullmatch(r"[a-fA-F0-9]{32}", sid):
        raise ValueError("Cần sessionid_ss gồm 32 ký tự hex, hoặc chuỗi Cookie có sessionid_ss.")
    return sid

def redact_auth(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if isinstance(v, str) and v and
                    re.search(r"cookie|session_key|(?:^|_)token|password|order_secret", k, re.I)
                    else redact_auth(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_auth(v) for v in value]
    return value

def summarize_verification(headers) -> dict | None:
    """Decode diagnostic fields from both challenge headers; never expose tickets."""
    normalized = {k.lower(): v for k, v in headers.items()}
    sources = {}
    for name in ("oec-verify", "x-vc-bdturing-parameters"):
        raw = normalized.get(name)
        if not raw: continue
        info = {"present": True}
        try:
            try: decoded = json.loads(unquote(raw))
            except ValueError: decoded = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
            if isinstance(decoded, dict):
                info.update({k: decoded[k] for k in ("code", "from", "type", "region", "subtype")
                             if isinstance(decoded.get(k), (str, int, bool))})
                info["detail_present"] = bool(decoded.get("detail"))
                info["verify_ticket_present"] = bool(decoded.get("verify_ticket"))
        except (ValueError, TypeError):
            pass
        sources[name] = info
    if not sources: return None
    result = {"present": True, "sources": sources}
    for info in sources.values():
        for key in ("code", "from", "type", "region", "subtype"):
            if key in info: result.setdefault(key, info[key])
    if "oec-verify" in sources: result["oec_verify_present"] = True
    return result

class TikTokAPIError(Exception):
    def __init__(self, kind: str, endpoint: str, code: Any = None, http_status: int | None = None, verification: dict | None = None):
        self.kind, self.endpoint, self.code, self.http_status = kind, endpoint, code, http_status
        self.verification = verification
        super().__init__(kind)
    def as_dict(self) -> dict:
        messages = {
            "verification_required": "TikTok yêu cầu xác minh/CAPTCHA. Hoàn tất trong app rồi chạy lại; chế độ all hỗ trợ --resume.",
            "api_error": "Máy chủ từ chối request; xem code và endpoint.",
            "transport_error": "Không kết nối được tới máy chủ.",
            "invalid_response": "Máy chủ không trả JSON hợp lệ.",
            "pagination_stalled": "Phân trang không tiến triển; đã dừng để tránh lặp vô hạn.",
            "identity_mismatch": "Mã đơn trả về không khớp mã đã yêu cầu.",
            "resume_account_mismatch": "Tệp tiếp tục thuộc một tài khoản khác.",
        }
        result = {"type": self.kind, "code": self.code, "http_status": self.http_status,
                  "endpoint": self.endpoint, "message": messages.get(self.kind, self.kind)}
        if self.verification: result["verification"] = self.verification
        return result

class TikTokShopClient:
    def __init__(self, cookie: str, context: dict | None = None, *,
                 context_path: str | Path | None = None, interval: float = 5,
                 timeout: float = 35, transport: httpx.BaseTransport | None = None,
                 refresh_timestamps: bool = True, proxy: str | None = None):
        self._sid = parse_session_cookie(cookie)
        if context is None:
            path = Path(context_path) if context_path else Path(__file__).with_name("device_context.json")
            context = json.loads(path.read_text(encoding="utf-8"))
        self.context = copy.deepcopy(context)
        self.base = self.context["base"].rstrip("/")
        if not re.fullmatch(r"https://oec[a-zA-Z0-9-]*\.tiktokv\.com", self.base):
            raise ValueError("Máy chủ OEC trong cấu hình không hợp lệ.")
        self.interval = max(0, interval)
        self.refresh_timestamps = refresh_timestamps
        self._last = 0.0
        self._http = httpx.Client(http2=True, timeout=timeout, follow_redirects=False,
                                  trust_env=False, transport=transport, proxy=proxy)
    def close(self):
        self._http.close()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        self.close()
    def _request(self, method: str, path: str, *, body=None, extra_query=None,
                 base=None, query=None) -> dict:
        params = dict(self.context["query"] if query is None else query)
        params.update(extra_query or {})
        if self.refresh_timestamps:
            if "ts" in params: params["ts"] = str(int(time.time()))
            if "_rticket" in params: params["_rticket"] = str(int(time.time() * 1000))
        headers = {"Accept": "application/json", "Cookie": "sessionid_ss=" + self._sid}
        if body is not None: headers["Content-Type"] = "application/json"
        time.sleep(max(0, self.interval - (time.monotonic() - self._last)))
        try:
            response = self._http.request(method, (base or self.base) + path,
                                          params=params, headers=headers, json=body)
            self._last = time.monotonic()
        except httpx.HTTPError:
            raise TikTokAPIError("transport_error", path) from None
        try:
            value = response.json()
        except (ValueError, TypeError):
            raise TikTokAPIError("invalid_response", path, http_status=response.status_code) from None
        if not isinstance(value, dict):
            raise TikTokAPIError("invalid_response", path, http_status=response.status_code)
        code = value.get("code", value.get("status_code"))
        if str(code) == "10000":
            verification = summarize_verification(response.headers)
            raise TikTokAPIError("verification_required", path, code, response.status_code, verification)
        success = code == 0 or (code is None and value.get("message") == "success")
        if response.is_error or not success:
            raise TikTokAPIError("api_error", path, code, response.status_code)
        return value
    def account(self) -> dict:
        value = self._request("GET", "/passport/account/info/v2/", base="https://api-va.tiktokv.com",
                              query={"aid": "1233", "app_name": "musical_ly", "device_platform": "android",
                                     "version_code": "470104", "scene": "boot"})
        data = value.get("data") or {}
        created = data.get("user_create_time")
        created_text = None
        if isinstance(created, (int, float)):
            stamp = created / 1000 if created > 10**12 else created
            created_text = dt.datetime.fromtimestamp(stamp, dt.timezone(dt.timedelta(hours=7))).isoformat()
        return {"username": data.get("username"), "nickname": data.get("screen_name") or data.get("name"),
                "name": data.get("name"), "user_id": str(data.get("user_id_str") or data.get("user_id") or ""),
                "email": data.get("email"), "phone": data.get("mobile"),
                "phone_is_masked": bool(re.search(r"\*|•|[xX]", str(data.get("mobile") or ""))),
                "country": data.get("store_country"), "country_name": "Việt Nam" if data.get("store_country") == "vn" else data.get("store_country"), "country_code": data.get("country_code"),
                "created_at": created_text, "avatar_url": data.get("avatar_url"), "api_fields": redact_auth(data)}
    def addresses(self) -> list[dict]:
        value = self._request("POST", ADDRESS_LIST)
        result = []
        for item in (value.get("data") or {}).get("shipping_address_list", []):
            address = item.get("shipping_address") or {}
            fields = {x.get("key"): x.get("value") for x in address.get("items", [])}
            phone = fields.get("plain_phone") or fields.get("phone")
            result.append({"id": address.get("id"), "name": fields.get("name"), "phone": phone,
                           "phone_masked_display": fields.get("phone"),
                           "phone_region_code": fields.get("phone_region_code"),
                           "address": fields.get("address"), "address_detail": fields.get("address_detail"),
                           "is_default": str(fields.get("default", "")).lower() in ("true", "1"),
                           "api_fields": redact_auth(item)})
        return result
    def iter_order_pages(self):
        cursor = None
        seen = set()
        while True:
            body = dict(self.context["order_initial_body"] if cursor is None else self.context["order_page_body"])
            if cursor is not None: body["next_cursor"] = cursor
            value = self._request("POST", ORDER_LIST, body=body)
            data = value.get("data") or {}
            global_data = data.get("global") or {}
            orders = (global_data.get("recommend_info") or {}).get("orders") or []
            more = bool(global_data.get("has_more"))
            next_cursor = global_data.get("next_cursor")
            yield {"orders": orders, "has_more": more, "next_cursor": next_cursor, "api_data": data}
            if not more: return
            if not next_cursor or next_cursor in seen:
                raise TikTokAPIError("pagination_stalled", ORDER_LIST)
            seen.add(next_cursor)
            cursor = next_cursor
    def orders(self, limit: int | None = None) -> list[dict]:
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("limit phải là số nguyên dương.")
        result = {}
        for page in self.iter_order_pages():
            for row in page["orders"]:
                result[str(row["order_id"])] = row
                if limit is not None and len(result) >= limit: return list(result.values())
        return list(result.values())
    def one_order_detail(self) -> dict | None:
        """Select one order from this session's list, then stop after its detail."""
        for page in self.iter_order_pages():
            if page["orders"]:
                return self.order_detail(str(page["orders"][0]["order_id"]))
        return None
    def order_detail(self, order_id: str) -> dict:
        order_id = str(order_id)
        if not re.fullmatch(r"\d{12,}", order_id):
            raise ValueError("order_id phải là mã đơn hợp lệ thuộc tài khoản.")
        body = {**self.context["order_detail_body"], "main_order_id": order_id}
        value = self._request("POST", ORDER_DETAIL, body=body)
        data = value.get("data") or {}
        actual = str((data.get("global") or {}).get("track_data", {}).get("order_id", ""))
        if actual != order_id: raise TikTokAPIError("identity_mismatch", ORDER_DETAIL)
        return {"order_id": order_id,
                "view_blocks": [(row.get("render_data") or {}).get("view_data") or {} for row in data.get("data", [])],
                "api_data": redact_auth(data)}
    def iter_voucher_pages(self, status: str):
        if status not in STATUSES: raise ValueError("status: unused, used hoặc expired")
        query = dict(self.context["voucher_query"][str(STATUSES[status])])
        offset = 0
        seen = set()
        while True:
            query["offset"] = str(offset)
            value = self._request("GET", VOUCHER_LIST, extra_query=query)
            data = value.get("data") or {}
            rows = data.get("vouchers") or []
            more = bool(data.get("has_more"))
            yield {"vouchers": rows, "has_more": more, "offset": offset, "api_data": data}
            if not more: return
            fingerprint = json.dumps(rows, sort_keys=True, ensure_ascii=False)
            if not rows or fingerprint in seen: raise TikTokAPIError("pagination_stalled", VOUCHER_LIST)
            seen.add(fingerprint)
            offset += len(rows)
            if "voucher_page_version" in data: query["voucher_page_version"] = str(data["voucher_page_version"])
    @staticmethod
    def voucher_view(row: dict) -> dict:
        return {"voucher_id": row.get("voucher_id"), "status": row.get("status"), "title": row.get("title"),
                "discount": row.get("discount_text") or row.get("face_value_format_text"),
                "threshold": row.get("threshold_text"), "discount_limit": row.get("discount_limit_text"),
                "valid_time": row.get("valid_time_text"), "usable_start_time": row.get("usable_start_time"),
                "usable_end_time": row.get("usable_end_time"), "shop": row.get("shop_name_text") or row.get("cost_role_text"),
                "related_order_id": row.get("main_order_id"), "unusable_reason": row.get("unusable_reason_text"),
                "api_fields": redact_auth(row)}
    def vouchers(self, status: str, limit: int | None = None) -> list[dict]:
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("limit phải là số nguyên dương.")
        result = {}
        for page in self.iter_voucher_pages(status):
            for row in page["vouchers"]:
                key = str(row.get("voucher_id") or json.dumps(row, sort_keys=True))
                result[key] = self.voucher_view(row)
                if limit is not None and len(result) >= limit: return list(result.values())
        return list(result.values())
    def lookup(self, *, order_limit=10, detail_limit=3, voucher_limit=10, checkpoint=None) -> dict:
        """Bounded lookup with separate category outcomes and partial-data checkpoints."""
        if any(type(n) is not int or n < 1 for n in (order_limit, voucher_limit)) or type(detail_limit) is not int or detail_limit < 0:
            raise ValueError("Giới hạn đơn/voucher phải > 0; giới hạn chi tiết phải >= 0.")
        result = {"ok": False, "status": "running", "limits": {"orders":order_limit,"order_details":detail_limit,"vouchers_per_status":voucher_limit},
                  "orders":[],"order_details":{},"vouchers":{},"complete":{},"errors":[]}
        def save():
            if checkpoint: checkpoint(result)
        def error_for(category, error):
            result["errors"].append({"category":category,**error.as_dict()})
            result["complete"][category] = False
            save()
        try:
            rows = {}
            for page in self.iter_order_pages():
                for row in page["orders"]:
                    rows[str(row["order_id"])] = row
                    if len(rows) >= order_limit: break
                result["orders"] = list(rows.values());save()
                if len(rows) >= order_limit: break
            result["complete"]["orders"] = True;save()
        except TikTokAPIError as error: error_for("orders", error)
        if result["orders"]:
            try:
                for row in result["orders"][:detail_limit]:
                    oid = str(row["order_id"])
                    result["order_details"][oid] = self.order_detail(oid);save()
                result["complete"]["order_details"] = True;save()
            except TikTokAPIError as error: error_for("order_details", error)
        else:
            result["complete"]["order_details"] = result["complete"].get("orders",False)
        for status in STATUSES:
            category = "vouchers_" + status
            result["vouchers"][status] = []
            try:
                rows = {}
                for page in self.iter_voucher_pages(status):
                    for row in page["vouchers"]:
                        key = str(row.get("voucher_id") or json.dumps(row,sort_keys=True))
                        rows[key] = self.voucher_view(row)
                        if len(rows) >= voucher_limit: break
                    result["vouchers"][status] = list(rows.values());save()
                    if len(rows) >= voucher_limit: break
                result["complete"][category] = True;save()
            except TikTokAPIError as error: error_for(category,error)
        result["ok"] = not result["errors"]
        result["status"] = "complete_with_limits" if result["ok"] else ("verification_required" if any(e["type"]=="verification_required" for e in result["errors"]) else "incomplete")
        save()
        return result
    def collect(self, *, include_details=True, previous=None, checkpoint: Callable[[dict], None] | None = None) -> dict:
        result = copy.deepcopy(previous) if previous else {"account": None, "addresses": [], "vouchers": {}, "orders": [], "order_details": {}, "complete": {}}
        result["errors"] = []
        result["status"] = "running"
        def save():
            result["ok"] = result["status"] == "complete"
            if checkpoint: checkpoint(result)
        try:
            account = self.account()
            if result.get("account") and result["account"].get("user_id") != account["user_id"]:
                raise TikTokAPIError("resume_account_mismatch", "/passport/account/info/v2/")
            result["account"] = account; result["complete"]["account"] = True; save()
            if not result["complete"].get("addresses"):
                result["addresses"] = self.addresses();result["complete"]["addresses"] = True;save()
            result["account"]["default_shipping_address"] = next((a for a in result["addresses"] if a.get("is_default")), None)
            for status in STATUSES:
                label = "vouchers_" + status
                if result["complete"].get(label): continue
                rows = {str(x["voucher_id"]): x for x in result["vouchers"].get(status, [])}
                for page in self.iter_voucher_pages(status):
                    for row in page["vouchers"]:
                        key = str(row.get("voucher_id") or json.dumps(row, sort_keys=True))
                        rows[key] = self.voucher_view(row)
                    result["vouchers"][status] = list(rows.values());save()
                result["complete"][label] = True;save()
            if not result["complete"].get("orders"):
                rows = {str(x["order_id"]): x for x in result["orders"]}
                for page in self.iter_order_pages():
                    for row in page["orders"]: rows[str(row["order_id"])] = row
                    result["orders"] = list(rows.values());save()
                result["complete"]["orders"] = True;save()
            if include_details:
                for row in result["orders"]:
                    oid = str(row["order_id"])
                    if oid not in result["order_details"]:
                        result["order_details"][oid] = self.order_detail(oid);save()
                result["complete"]["order_details"] = True
            result["status"] = "complete"
        except TikTokAPIError as error:
            if error.kind == "resume_account_mismatch": raise
            result["errors"].append(error.as_dict())
            result["status"] = error.kind if error.kind == "verification_required" else "incomplete"
        save()
        return result
