"""GET-only HTTP and privacy checks for marketing metadata."""

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.adapters.connectors.amplitude import AmplitudeConnector
from gungye_wiki.adapters.connectors.braze import BrazeConnector
from gungye_wiki.adapters.connectors.tool_import import import_tool
from gungye_wiki.domain import marketing_md
from gungye_wiki.domain.marketing_md import event_code_links, marketing_document, safe_text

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
    def _braze_unit(self, fields: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                raw = json.dumps({"name": "Campaign", **fields}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args) -> None:
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as tmp:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            thread.start()
            try:
                reader = BrazeConnector(base_url=f"http://127.0.0.1:{server.server_port}", token="test-only")
                spec = reader.sync_unit(reader.parse_target(CAMPAIGN), source_name="manual", source_dir=tmp)
                return (Path(tmp) / f"{spec.unit_id}.unit.md").read_text(), spec.keywords
            finally:
                server.shutdown()
                thread.join()

    def test_braze_webhook_json_keeps_only_reusable_customer_fields(self) -> None:
        template = {"nested": [{"customer_id": "synthetic-001", "user_id": "{{${user_id}}}",
                                "braze_id": "synthetic-002", "amplitude_id": "synthetic-003",
                                "counts": [987654], "greeting": "Hi {{${first_name}}}",
                                "unknown": "discard-me", "items": ["discard-me", True, None]}]}
        encoded = json.dumps(template)
        for body in (template, encoded, json.dumps(encoded), json.dumps(json.dumps(encoded)),
                     json.dumps({"nested": json.dumps(encoded)})):
            with self.subTest(body=body):
                text, _ = self._braze_unit({"messages": {"webhook": {"body": body}}})
                for excluded in ("customer_id", "braze_id", "amplitude_id", "987654", "counts",
                                 "synthetic-", "discard-me", "unknown", "items"):
                    self.assertNotIn(excluded, text)
                self.assertIn("{{${user_id}}}", text)
                self.assertIn("Hi {{${first_name}}}", text)

    def test_braze_rejects_deep_body_before_writing(self) -> None:
        body = "[" * 1100 + "0" + "]" * 1100
        with patch("gungye_wiki.adapters.connectors._unit.write_unit") as write:
            with self.assertRaisesRegex(ValueError, "nesting limit"):
                self._braze_unit({"messages": {"webhook": {"body": body}}})
            write.assert_not_called()

    def test_braze_rejects_free_text_customer_information_before_writing(self) -> None:
        for body in (
            "담당자는 a@example.org입니다.",
            "담당자는 é@예제.co.kr입니다.",
            "Contact é@example.org",
            "a@example.org.",
            "customer_id\n: synthetic-demo-01",
        ):
            response = {"name": "Campaign", "messages": {"webhook": {"body": body}}}
            reader = BrazeConnector(base_url=CAMPAIGN, token="test-only", http_get_json=lambda *_: response)
            with self.subTest(body=body), tempfile.TemporaryDirectory() as tmp:
                with patch("gungye_wiki.adapters.connectors._unit.write_unit") as write:
                    with self.assertRaisesRegex(ValueError, "customer information"):
                        reader.sync_unit(reader.parse_target(CAMPAIGN), source_name="manual", source_dir=tmp)
                    write.assert_not_called()
                self.assertEqual(list(Path(tmp).glob("*.unit.md")), [])

    def test_braze_preserves_customer_placeholder_after_line_break(self) -> None:
        body = "customer_id\n: {{${user_id}}}"
        text, _ = self._braze_unit({"messages": {"webhook": {"body": body}}})
        self.assertIn(body, text)

    def test_braze_template_limits_apply_before_writing(self) -> None:
        encoded = '{"body": "Welcome"}'
        for _ in range(4):
            encoded = json.dumps(encoded)
        for body, limit in (("[" * 17 + "0" + "]" * 17, "nesting"),
                            ("[" + " " * 65_536 + "]", "size"),
                            (encoded, "encoding depth"), ([0] * 512, "node")):
            with self.subTest(limit=limit), patch("gungye_wiki.adapters.connectors._unit.write_unit") as write:
                with self.assertRaisesRegex(ValueError, f"exceeds {limit}"):
                    self._braze_unit({"messages": {"webhook": {"body": body}}})
                write.assert_not_called()

    def test_safe_text_scans_long_input_with_linear_work(self) -> None:
        def count_candidates(text: str) -> int:
            with (
                patch.object(marketing_md, "_has_email", wraps=marketing_md._has_email) as email,
                patch.object(marketing_md, "_has_phone", wraps=marketing_md._has_phone) as phone,
                patch.object(
                    marketing_md, "_has_private_assignment", wraps=marketing_md._has_private_assignment
                ) as assignment,
                patch.object(marketing_md, "_private_name", wraps=marketing_md._private_name) as candidate,
            ):
                self.assertEqual(safe_text(text), text.strip())
                email.assert_called()
                phone.assert_called()
                assignment.assert_called()
                return candidate.call_count

        unit = "Note a@example.1org ref: reusable_item 12-34 "
        repeats = 200
        count_n = count_candidates(unit * repeats)
        count_4n = count_candidates(unit * (4 * repeats))
        self.assertGreaterEqual(count_n, repeats)
        self.assertEqual(count_4n, 4 * count_n)
        count_candidates(unit * (1_048_576 // len(unit)))

        prose = "A reusable message for the campaign. " * 30
        self.assertEqual(safe_text(prose), prose.strip())

    def test_braze_conversion_behavior_and_push_alert(self) -> None:
        text, keywords = self._braze_unit({
            "conversion_behaviors": [{"type": "Clicks Email", "custom_event_name": EVENT}],
            "messages": {"ios_push": {"alert": "Welcome back"},
                         "push": {"alert": {"title": "Welcome", "subtitle": "Offer", "body": "Browse today's offers"}}},
        })
        for word in ("Clicks Email", EVENT, "Welcome back", "Welcome", "Offer", "Browse today's offers"):
            self.assertIn(word, text)
        self.assertIn("Clicks Email", keywords)
        self.assertIn(EVENT, keywords)

    def test_amplitude_sync_writes_links_for_documented_events(self) -> None:
        sha = "a1b2c3d4" * 5
        url = f"https://github.com/example/shop/blob/{sha}"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "events.py").write_text(f'track("{EVENT} 전")\ntrack("{EVENT}")\n', encoding="utf-8")
            reader = AmplitudeConnector(project_id="34", token="test-only", http_get_json=lambda *_: AMPLITUDE,
                                        code_sources=[(root, url)])
            spec = reader.sync_unit(reader.parse_target(CHART), source_name="manual", source_dir=tmp)
            saved = (root / f"{spec.unit_id}.unit.md").read_text()
            link = f"{url}/events.py#L2"
            self.assertIn(f"<{link}>", saved)
            try:
                from markdown_it import MarkdownIt
            except ImportError:
                pass
            else:
                self.assertEqual(MarkdownIt().render(saved).count(f'<a href="{link}">'), 1)
            self.assertIn(EVENT, spec.keywords)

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

    def test_private_assignments_require_a_complete_placeholder(self) -> None:
        for value in ('user id = "customer-value"', '{"customer_id": "customer-value"',
                      "braze-id: {{ user_id }} customer-value", "Call +1 (212) 555-0123 or 212-555-0123",
                      "Contact nobody@example.org."):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "customer information"):
                safe_text(value)
        for value in ('user id = "{{ user_id }}"', "braze-id: {{ ${user_id} }};", "Preview output truncatedness"):
            self.assertEqual(safe_text(value), value)
