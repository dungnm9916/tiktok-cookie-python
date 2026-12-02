import copy
import json
import unittest
from unittest.mock import patch, MagicMock
import contextlib
import io
import tempfile
from pathlib import Path
import httpx
from client import TikTokShopClient, TikTokAPIError, parse_session_cookie, summarize_verification

SID = "0" * 32
IDS = ["587212366710014992", "587184634522403856"]
CONTEXT = {
    "base": "https://oec22-normal-alisg.tiktokv.com", "query": {"aid": "1233", "device_id": "test-device"},
    "order_initial_body": {"request_type": "init_data", "page_size": 10, "tab": 0},
    "order_page_body": {"request_type": "load_more_data", "page_size": 10, "tab": 0},
    "order_detail_body": {"fe_version": "1", "request_type": "init_data"},
    "voucher_query": {str(i): {"status": str(i), "offset": "0", "count": "10"} for i in (1, 2, 3)}
}

class ClientTests(unittest.TestCase):
    def test_proxy_file_selects_once_and_encodes_credentials(self):
        from proxy_config import choose_proxy_file
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"proxies.txt"
            path.write_text("# test\n127.0.0.1:8080:user:p@ss\\\n127.0.0.2:8081:user:pass\n",encoding="utf-8")
            with patch("proxy_config.secrets.choice",side_effect=lambda rows:rows[0]) as choice:
                selected=choose_proxy_file(path)
            self.assertEqual(selected,"http://user:p%40ss@127.0.0.1:8080")
            choice.assert_called_once()

    def test_bad_proxy_file_does_not_expose_credentials(self):
        from proxy_config import choose_proxy_file
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"proxies.txt"
            path.write_text("host:bad-port:user:secret-value",encoding="utf-8")
            with self.assertRaises(ValueError) as raised:choose_proxy_file(path)
            self.assertNotIn("secret-value",str(raised.exception))

    def test_cli_defaults_to_one_detail(self):
        import main
        fake = MagicMock()
        fake.__enter__.return_value = fake
        fake.one_order_detail.return_value = {"order_id":IDS[0],"view_blocks":[],"api_data":{}}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)/"result.json"
            with patch("sys.argv", ["main.py","--output",str(target)]), patch.dict("os.environ", {"TIKTOK_SESSIONID_SS":SID}), patch.object(main,"TikTokShopClient",return_value=fake), contextlib.redirect_stdout(io.StringIO()):
                status = main.main()
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["order_detail"]["order_id"], IDS[0])
        fake.one_order_detail.assert_called_once_with()
        fake.collect.assert_not_called()

    def test_cookie_inputs_and_injection_rejection(self):
        self.assertEqual(parse_session_cookie(SID), SID)
        self.assertEqual(parse_session_cookie("Cookie: other=value; sessionid_ss="+SID+"; sid_tt=ignored"), SID)
        with self.assertRaises(ValueError): parse_session_cookie("sessionid_ss="+SID+"\r\nInjected: x")
        with self.assertRaises(ValueError): parse_session_cookie("not-a-cookie")

    def test_verification_diagnostics_exclude_challenge_secrets(self):
        import base64
        challenge = base64.urlsafe_b64encode(json.dumps({"code":"10000", "type":"verify", "from":"oec_whale", "region":"sg", "token":"private-challenge"}).encode()).decode()
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"code":"10000"}, headers={"X-Vc-Bdturing-Parameters":challenge}))
        with TikTokShopClient(SID, CONTEXT, transport=transport, interval=0) as client:
            with self.assertRaises(TikTokAPIError) as raised: client.order_detail(IDS[0])
        error = raised.exception.as_dict()
        self.assertEqual(error["type"], "verification_required")
        self.assertEqual(error["verification"]["from"], "oec_whale")
        self.assertNotIn("private-challenge", json.dumps(error))

    def test_oec_verify_header_used_by_apk(self):
        challenge = json.dumps({"region":"sg", "subtype":"verify", "verify_ticket":"secret", "detail":"private"})
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"code":10000}, headers={"oec-verify":challenge}))
        with TikTokShopClient(SID, CONTEXT, transport=transport, interval=0) as client:
            with self.assertRaises(TikTokAPIError) as raised: client.order_detail(IDS[0])
        info = raised.exception.as_dict()["verification"]
        self.assertTrue(info["oec_verify_present"])
        self.assertEqual(info["subtype"], "verify")
        self.assertNotIn("secret", json.dumps(info))
        self.assertNotIn("private", json.dumps(info))

    def test_distinct_challenge_headers_are_both_retained(self):
        import base64
        info=summarize_verification({"Oec-Verify":json.dumps({"subtype":"slide","region":"sg","detail":"private-detail","verify_ticket":"private-ticket"}),
                                     "X-Vc-Bdturing-Parameters":base64.urlsafe_b64encode(json.dumps({"code":"10000","type":"verify","from":"oec_whale"}).encode()).decode()})
        self.assertEqual(info["subtype"],"slide")
        self.assertEqual(info["from"],"oec_whale")
        self.assertEqual(len(info["sources"]),2)
        self.assertTrue(info["sources"]["oec-verify"]["verify_ticket_present"])
        self.assertNotIn("private-",json.dumps(info))

    def test_malformed_challenge_header_does_not_hide_other_header(self):
        info=summarize_verification({"oec-verify":"not-valid-json", "x-vc-bdturing-parameters":json.dumps({"type":"verify"})})
        self.assertEqual(info["type"],"verify")

    def handler(self, detail_challenge=False, wrong_identity=False):
        self.requests = []
        def respond(request):
            self.requests.append(request)
            self.assertEqual(request.headers["cookie"], "sessionid_ss="+SID)
            self.assertNotIn("x-tt-token", request.headers)
            path = request.url.path
            body = json.loads(request.content) if request.content else {}
            if path == "/passport/account/info/v2/":
                return httpx.Response(200, json={"message": "success", "data": {"username": "test", "screen_name": "Test", "user_id_str": "owner-1", "mobile": "12***89", "email": "", "store_country": "vn"}})
            if "shipping_address/get" in path:
                return httpx.Response(200, json={"code": 0, "data": {"shipping_address_list": []}})
            if path.endswith("voucher/list"):
                status = request.url.params["status"]
                return httpx.Response(200, json={"code": 0, "data": {"has_more": False, "vouchers": [{"voucher_id": "voucher-"+status, "status": int(status)}]}})
            if "order_list/get" in path:
                if body["request_type"] == "init_data":
                    rows, more, cursor = [{"order_id": IDS[0]}], True, "opaque-cursor-from-server"
                else:
                    self.assertEqual(body["next_cursor"], "opaque-cursor-from-server")
                    rows, more, cursor = [{"order_id": IDS[1]}], False, None
                return httpx.Response(200, json={"code": 0, "data": {"global": {"has_more": more, "next_cursor": cursor, "recommend_info": {"orders": rows}}}})
            if "order_detail/get" in path:
                if detail_challenge: return httpx.Response(200, json={"code": 10000})
                oid = IDS[1] if wrong_identity else body["main_order_id"]
                return httpx.Response(200, json={"code": 0, "data": {"data": [], "global": {"track_data": {"order_id": oid}}}})
            raise AssertionError("Unexpected endpoint: "+path)
        return httpx.MockTransport(respond)

    def test_complete_pipeline_pagination_and_statuses(self):
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler()) as client:
            result = client.collect()
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "complete")
        self.assertEqual(len(result["orders"]), 2)
        self.assertEqual(set(result["order_details"]), set(IDS))
        self.assertEqual([result["vouchers"][s][0]["status"] for s in ("unused", "used", "expired")], [1, 2, 3])

    def test_one_detail_stops_without_downloading_history(self):
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler()) as client:
            result = client.one_order_detail()
        self.assertEqual(result["order_id"], IDS[0])
        self.assertEqual([r.url.path for r in self.requests], ["/api/v1/trade/bff/order_list/get", "/api/v1/trade/bff/order_detail/get"])

    def test_one_detail_does_not_invent_an_order_for_empty_list(self):
        calls = []
        def respond(request):
            calls.append(request)
            return httpx.Response(200, json={"code":0,"data":{"global":{"has_more":False,"recommend_info":{"orders":[]}}}})
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=httpx.MockTransport(respond)) as client:
            self.assertIsNone(client.one_order_detail())
        self.assertEqual(len(calls), 1)

    def test_order_limits_10_and_20_stop_at_page_boundary(self):
        for limit, expected_calls in [(10,1),(20,2)]:
            with self.subTest(limit=limit):
                calls=[]
                def respond(request):
                    calls.append(request)
                    page=len(calls)
                    rows=[{"order_id":str(100000000000000000+(page-1)*10+i)} for i in range(10)]
                    return httpx.Response(200,json={"code":0,"data":{"global":{"has_more":True,"next_cursor":str(page),"recommend_info":{"orders":rows}}}})
                with TikTokShopClient(SID,CONTEXT,interval=0,transport=httpx.MockTransport(respond)) as client:
                    self.assertEqual(len(client.orders(limit=limit)),limit)
                self.assertEqual(len(calls),expected_calls)

    def test_lookup_limits_details_and_checks_all_voucher_groups(self):
        with TikTokShopClient(SID,CONTEXT,interval=0,transport=self.handler()) as client:
            result=client.lookup(order_limit=1,detail_limit=1,voucher_limit=1)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["orders"]),1)
        self.assertEqual(len(result["order_details"]),1)
        self.assertEqual(set(result["vouchers"]),{"unused","used","expired"})
        self.assertEqual(len(self.requests),5)

    def test_lookup_preserves_partial_orders_when_second_page_challenges(self):
        base_handler=self.handler()
        def respond(request):
            if "order_list/get" in request.url.path and json.loads(request.content)["request_type"]=="load_more_data":
                return httpx.Response(200,json={"code":10000})
            return base_handler.handle_request(request)
        with TikTokShopClient(SID,CONTEXT,interval=0,transport=httpx.MockTransport(respond)) as client:
            result=client.lookup(order_limit=20,detail_limit=1,voucher_limit=1)
        self.assertEqual(len(result["orders"]),1)
        self.assertFalse(result["complete"]["orders"])
        self.assertEqual(result["errors"][0]["category"],"orders")
        self.assertEqual(set(result["vouchers"]),{"unused","used","expired"})

    def test_lookup_stops_detail_calls_at_challenge_but_checks_vouchers(self):
        with TikTokShopClient(SID,CONTEXT,interval=0,transport=self.handler(detail_challenge=True)) as client:
            result=client.lookup(order_limit=2,detail_limit=2,voucher_limit=1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["errors"][0]["category"],"order_details")
        self.assertEqual(len([r for r in self.requests if "order_detail/get" in r.url.path]),1)
        self.assertTrue(all(result["complete"]["vouchers_"+s] for s in ("unused","used","expired")))

    def test_verification_preserves_partial_result_and_stops(self):
        snapshots = []
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler(detail_challenge=True)) as client:
            result = client.collect(checkpoint=lambda x: snapshots.append(copy.deepcopy(x)))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "verification_required")
        self.assertEqual(result["errors"][0]["code"], 10000)
        self.assertEqual(len(result["orders"]), 2)
        self.assertEqual(len([r for r in self.requests if "order_detail/get" in r.url.path]), 1)
        self.assertTrue(snapshots[-1]["complete"]["orders"])

    def test_resume_skips_completed_details(self):
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler()) as client:
            previous = client.collect()
        previous["order_details"].pop(IDS[1]);previous["complete"]["order_details"] = False
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler()) as client:
            result = client.collect(previous=previous)
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.requests), 2)  # fresh account identity + one missing detail

    def test_resume_rejects_other_account(self):
        previous = {"account": {"user_id": "different-owner"}, "addresses": [], "vouchers": {}, "orders": [], "order_details": {}, "complete": {}}
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler()) as client:
            with self.assertRaises(TikTokAPIError) as raised: client.collect(previous=previous)
        self.assertEqual(raised.exception.kind, "resume_account_mismatch")

    def test_detail_identity_is_checked(self):
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=self.handler(wrong_identity=True)) as client:
            with self.assertRaises(TikTokAPIError) as raised: client.order_detail(IDS[0])
        self.assertEqual(raised.exception.kind, "identity_mismatch")

    def test_repeated_cursor_is_rejected(self):
        calls = []
        def respond(request):
            calls.append(request)
            return httpx.Response(200, json={"code": 0, "data": {"global": {"has_more": True, "next_cursor": "same", "recommend_info": {"orders": []}}}})
        with TikTokShopClient(SID, CONTEXT, interval=0, transport=httpx.MockTransport(respond)) as client:
            with self.assertRaises(TikTokAPIError): client.orders()
        self.assertEqual(len(calls), 2)

if __name__ == "__main__": unittest.main()
