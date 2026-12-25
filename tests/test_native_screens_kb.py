"""The screens of a React Native app in a knowledge base: a whole run of the map."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from test_map_kb import KbCase, commit  # noqa: E402
from test_native_screens import app  # noqa: E402


class TestScreensInTheKb(KbCase):
    def test_a_screen_leads_to_a_screen_and_an_open_name_is_listed(self) -> None:
        files = app('<Stack.Screen name="Orders" component={Orders} /><Stack.Screen name="Order" component={One} />')
        del files["src/orders.tsx"]  # the repository has an orders.ts, which `./orders` means
        files["src/App.tsx"] = files["src/App.tsx"].replace("./orders", "./views")
        files["src/views.tsx"] = """export function Orders({ navigation, route }) {
  return <List onPress={() => navigation.navigate('Order')} onLongPress={() => navigation.navigate(route.params.next)} />;
}
export function Order({ navigation }) { return <Text onPress={() => navigation.navigate('Gone')}>x</Text>; }
"""
        commit(self.root / "web", files)
        for _ in range(2):  # the second time the readings are taken from what was kept
            self.map()
            self.assertLessEqual({("route.web/SCREEN /Orders", "Orders"), ("route.web/SCREEN /Order", "Order")},
                                 {(src, dst.rpartition("::")[2]) for src, dst in self.edges("routes")})
            self.assertIn(("Orders", "route.web/SCREEN /Order"), {(src.rpartition("::")[2], dst) for src, dst in self.edges("requests")})
            self.assertEqual([(g["kind"], g["raw"]) for g in self.gaps("url-dynamic") if "views.tsx" in g["at"]], [("screen", "route.params.next")])
            self.assertEqual([(g["kind"], g["path"]) for g in self.gaps("no-route") if "views.tsx" in g["at"]], [("screen", "/Gone")])


if __name__ == "__main__":
    unittest.main()
