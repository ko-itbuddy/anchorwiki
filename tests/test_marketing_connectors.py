"""GET-only HTTP and privacy checks for marketing metadata."""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from kagkit.adapters.connectors.amplitude import AmplitudeConnector
from kagkit.adapters.connectors.braze import BrazeConnector
from kagkit.adapters.connectors.tool_import import import_tool
from kagkit.domain.marketing_md import event_code_links, marketing_document

EVENT = "가입 완료"
CHART = "https://app.amplitude.com/analytics/demo/chart/cart"
CAMPAIGN = "https://dashboard.braze.com/campaigns/demo"
AMPLITUDE = {
    "data": {"name": "Cart Funnel", "chart_url": CHART, "version": 2, "description": "Signup funnel",
             "definition": {"events": [{"event_type": EVENT}]},
             "properties": {"country": {"description": "Region"}, "device_id": "discard-me"},
             "series": [{"count": 923424, "user_id": "discard-me"}]},
}
BRAZE = {
    "name": "Signup follow-up", "enabled": True, "conversion_behaviors": [{"event_name": EVENT}],
    "messages": {"a": {"subject": "Welcome", "body": "Get started", "email": "discard-me",
                       "phone": "discard-me", "counts": [923424]}},
    "audience": [{"user_id": "discard-me", "email": "nobody@example.org"}],
}


class TestMarketing(unittest.TestCase):
    def test_live_adapters_only_get_and_store_documentation(self) -> None:
        seen: list[tuple[str, str]] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                seen.append((self.command, self.path))
                response: dict[str, Any]
                if "/event-properties" in self.path:
                    response = {"data": [{"property_name": "region", "description": "Market"},
                                         {"property_name": "alias", "classifications": ["PII"]}]}
                elif "/events/" in self.path:
                    response = {"data": {"event_type": "signup_done", "display_name": EVENT,
                                         "description": "Sent after signup finishes."}}
                else:
                    response = AMPLITUDE if self.path.startswith("/v1/") else BRAZE
                raw = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        amplitude = AmplitudeConnector(base_url=base, project_id="34", token="test-only")
        braze = BrazeConnector(base_url=base, token="test-only")
        event_url = "https://app.amplitude.com/analytics/demo/event/signup_done"
        with tempfile.TemporaryDirectory() as tmp:
            for reader, url in ((amplitude, CHART), (braze, CAMPAIGN), (amplitude, event_url)):
                spec = reader.sync_unit(reader.parse_target(url), source_name="manual", source_dir=tmp)
                text = (Path(tmp) / f"{spec.unit_id}.unit.md").read_text()
                self.assertIn(url, text)
                self.assertIn(EVENT, spec.keywords)
                self.assertTrue(any(word in "가입 완료 이벤트는 언제 보내지?" for word in spec.keywords))
                for excluded in ("923424", "device_id", "user_id", "discard-me", "nobody@example.org", "alias"):
                    self.assertNotIn(excluded, text)
                if url == event_url:
                    self.assertIn("region — Market", text)
        self.assertEqual(seen, [("GET", "/v1/projects/34/charts/cart?include_definition=true"),
                                ("GET", "/campaigns/details?campaign_id=demo"),
                                ("GET", "/v1/projects/34/events/signup_done"),
                                ("GET", "/v1/projects/34/events/signup_done/event-properties")])

    def test_import_sanitizes_and_event_code_links_use_exact_names(self) -> None:
        url = "https://github.com/example/shop/blob/main/events.py"
        source = f'track("{EVENT} 전")\ntrack("{EVENT}")\n'
        self.assertEqual(event_code_links(EVENT, source, url), (f"{url}#L2",))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "output.json"
            for reader, response, origin in (("amplitude", AMPLITUDE, CHART), ("braze", BRAZE, CAMPAIGN)):
                file.write_text(json.dumps(response), encoding="utf-8")
                record = import_tool(reader, file, origin_url=origin, source_name=reader, source_dir=tmp)
                stored = (Path(tmp) / f"{record['unit_id']}.unit.md").read_text()
                self.assertIn(origin, stored)
                self.assertIn(EVENT, stored)
                self.assertNotIn("discard-me", stored)
                self.assertNotIn("923424", stored)
                again = import_tool(reader, file, origin_url=origin, source_name=reader, source_dir=tmp)
                self.assertEqual(again["writes"], 0)

    def test_free_text_customer_information_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "customer information"):
            marketing_document("braze", {"name": "Campaign", "messages": [{"body": "Contact nobody@example.org"}]})
