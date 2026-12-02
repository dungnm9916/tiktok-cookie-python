import argparse
import getpass
import json
import os
from pathlib import Path
import sys
from client import TikTokShopClient, TikTokAPIError
from proxy_config import choose_proxy_file, normalize_proxy

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Nhập sessionid_ss, trả JSON tài khoản/địa chỉ/voucher/đơn hàng.")
    parser.add_argument("--action", choices=["all", "account", "addresses", "vouchers", "orders", "detail", "one-detail", "lookup"], default="one-detail")
    def positive(value):
        number = int(value)
        if number < 1: raise argparse.ArgumentTypeError("Giới hạn phải là số nguyên dương.")
        return number
    def nonnegative(value):
        number = int(value)
        if number < 0: raise argparse.ArgumentTypeError("Giới hạn chi tiết phải >= 0.")
        return number
    parser.add_argument("--limit", type=positive, default=10, help="Số đơn tối đa cho orders/lookup, mặc định 10")
    parser.add_argument("--detail-limit", type=nonnegative, default=3, help="Số chi tiết tối đa cho lookup")
    parser.add_argument("--voucher-limit", type=positive, help="Số voucher tối đa mỗi nhóm; lookup mặc định 10")
    parser.add_argument("--status", choices=["all", "unused", "used", "expired"], default="all")
    parser.add_argument("--order-id")
    parser.add_argument("--output", type=Path, default=Path("result.json"))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--no-details", action="store_true")
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--context", type=Path)
    parser.add_argument("--keep-captured-time", action="store_true")
    proxy_options = parser.add_mutually_exclusive_group()
    proxy_options.add_argument("--proxy", help="Proxy cố định; hoặc đặt biến TIKTOK_PROXY")
    proxy_options.add_argument("--proxy-file", type=Path, help="Chọn ngẫu nhiên đúng một proxy trong file khi khởi chạy")
    args = parser.parse_args()
    if args.resume and args.action != "all":
        parser.error("--resume chỉ hỗ trợ --action all")
    cookie = os.environ.get("TIKTOK_SESSIONID_SS") or getpass.getpass("Nhập sessionid_ss hoặc chuỗi Cookie: ")
    def save(value):
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(args.output)
    try:
        configured_proxy = args.proxy or os.environ.get("TIKTOK_PROXY")
        selected_proxy = choose_proxy_file(args.proxy_file) if args.proxy_file else (normalize_proxy(configured_proxy) if configured_proxy else None)
        with TikTokShopClient(cookie, context_path=args.context, interval=max(0, args.interval), refresh_timestamps=not args.keep_captured_time, proxy=selected_proxy) as client:
            if args.action == "all":
                previous = json.loads(args.output.read_text(encoding="utf-8")) if args.resume and args.output.exists() else None
                value = client.collect(include_details=not args.no_details, previous=previous, checkpoint=save)
            elif args.action == "account": value = {"ok": True, "account": client.account()}
            elif args.action == "addresses": value = {"ok": True, "addresses": client.addresses()}
            elif args.action == "orders": value = {"ok": True, "limit": args.limit, "orders": client.orders(limit=args.limit)}
            elif args.action == "lookup":
                value = client.lookup(order_limit=args.limit, detail_limit=args.detail_limit, voucher_limit=args.voucher_limit or 10, checkpoint=save)
            elif args.action == "one-detail":
                detail = client.one_order_detail()
                value = {"ok": True, "order_detail": detail, "empty_order_list": detail is None}
            elif args.action == "detail":
                if not args.order_id: parser.error("--action detail cần --order-id")
                value = {"ok": True, "order_detail": client.order_detail(args.order_id)}
            else:
                statuses = [args.status] if args.status != "all" else ["unused", "used", "expired"]
                value = {"ok": True, "vouchers": {s: client.vouchers(s,limit=args.voucher_limit) for s in statuses}}
        save(value)
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return 0 if value.get("ok") else 2
    except TikTokAPIError as error:
        value = {"ok": False, "errors": [error.as_dict()]}
        if error.kind != "resume_account_mismatch": save(value)
        print(json.dumps(value, ensure_ascii=False, indent=2));return 2
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "status": "interrupted", "message": "Đã dừng; kết quả đã lưu có thể tiếp tục bằng --resume."}, ensure_ascii=False));return 130
    except (ValueError, OSError) as error:
        print(json.dumps({"ok": False, "errors": [{"type": "configuration_error", "message": str(error)}]}, ensure_ascii=False));return 2

if __name__ == "__main__":
    raise SystemExit(main())
