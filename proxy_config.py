"""Select one proxy at startup. Never rotate in response to API verification."""
from pathlib import Path
import secrets
from urllib.parse import quote, urlsplit

def normalize_proxy(value: str) -> str:
    value = value.strip().rstrip("\\").strip()
    if any(c in value for c in ("\r", "\n", "\t")):
        raise ValueError("Proxy chứa ký tự không hợp lệ.")
    if "://" not in value:
        parts = value.split(":", 3)
        if len(parts) == 4:
            host, port, user, password = parts
            value = f"http://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}"
        elif len(parts) == 2:
            value = "http://" + value
        else:
            raise ValueError("Proxy phải có dạng HOST:PORT:USER:PASS hoặc URL HTTP.")
    try:
        parsed = urlsplit(value)
        valid = parsed.scheme in ("http", "https") and parsed.hostname and parsed.port and 1 <= parsed.port <= 65535 and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Địa chỉ proxy không hợp lệ.")
    return value

def choose_proxy_file(path: str | Path) -> str:
    rows = Path(path).read_text(encoding="utf-8-sig").splitlines()
    proxies = []
    for number, row in enumerate(rows, 1):
        if not row.strip() or row.lstrip().startswith("#"): continue
        try: proxy = normalize_proxy(row)
        except ValueError:
            raise ValueError(f"Proxy không hợp lệ tại dòng {number}; không hiển thị thông tin đăng nhập.") from None
        if proxy not in proxies: proxies.append(proxy)
    if not proxies:
        raise ValueError("File proxy không có proxy hợp lệ.")
    return secrets.choice(proxies)
