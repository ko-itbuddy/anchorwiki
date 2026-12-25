"""Screens of a React Native app: who shows them, and what leads to them. Nothing is guessed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from kagkit.adapters.route_map.native_screens import NativeScreenReader  # noqa: E402
from kagkit.domain.route_map import MapConfig, join, show_path  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

STACK = "import { createNativeStackNavigator } from '@react-navigation/native-stack';\n" \
        "import { Orders, Order as One } from './orders';\nconst Stack = createNativeStackNavigator();\n"
ORDERS = """import { useNavigation } from '@react-navigation/native';
export function Orders({ navigation }) {
  return <List onPress={() => navigation.navigate('Order', { id: 1 })} />;
}
export class Order extends Component { render() { return null; } }
"""


def app(screens: str, head: str = "") -> dict[str, str]:
    return {"src/App.tsx": STACK + head + "export default function App() {\n  return <Stack.Navigator>" + screens
            + "</Stack.Navigator>;\n}\n", "src/orders.tsx": ORDERS}


@NEEDS_PARSERS
class ScreenCase(unittest.TestCase):
    def read(self, files: dict[str, str]):
        return NativeScreenReader().read("app", files, MapConfig())

    def shown(self, files: dict[str, str]) -> tuple[set[str], list[str]]:
        """("SCREEN /Name function", ...) and the gaps of the screens."""
        read = self.read(files)
        return ({f"{r.verb} {show_path(r.path)} {r.handler}" for r in read.routes},
                sorted(f"{g.reason} {g.detail}".strip() for g in read.gaps if g.side == "route"))


class TestNavigators(ScreenCase):
    def test_a_screen_in_markup_leads_to_its_component(self) -> None:
        files = app('<Stack.Screen name="Orders" component={Orders} /><Stack.Screen name="Order" component={One}></Stack.Screen>')
        self.assertEqual(self.shown(files), ({"SCREEN /Orders Orders", "SCREEN /Order Order.render"}, []))
        first = self.read(files).routes[0]
        self.assertEqual((first.handler_file, first.handler_lines, first.line), ("src/orders.tsx", (2, 4), 5))

    def test_a_screen_in_an_object_leads_to_its_component(self) -> None:
        for made, wanted in (
            ("createNativeStackNavigator({ screens: { Orders, Order: { screen: One, options: { title: 'x' } } } })", []),
            ("createNativeStackNavigator({ groups: { all: { screens: { Orders, Order: One } } } })", []),
            ("createNativeStackNavigator({ screens: { ...common, Order: One } })", []),
            ("createNativeStackNavigator({ screens: { ...given(), Orders, Order: One } })", ["dynamic_screen"]),
            ("createNativeStackNavigator({ screens: { Orders, Order: One, [given]: One } })", ["dynamic_screen given"]),
        ):
            with self.subTest(made):
                source = STACK + f"const common = {{ Orders }};\nexport const Root = {made};\n"
                self.assertEqual(self.shown({"src/App.tsx": source, "src/orders.tsx": ORDERS}),
                                 ({"SCREEN /Orders Orders", "SCREEN /Order Order.render"}, wanted))

    def test_the_old_object_form_names_the_screens_at_once(self) -> None:
        source = "import { createStackNavigator } from 'react-navigation-stack';\nimport { Orders, Order } from './orders';\n" \
                 "export default createStackNavigator({ Orders: { screen: Orders }, Order }, { initialRouteName: 'Orders' });\n"
        self.assertEqual(self.shown({"src/App.js": source, "src/orders.js": ORDERS}),
                         ({"SCREEN /Orders Orders", "SCREEN /Order Order.render"}, []))

    def test_a_name_is_followed_to_its_text_and_otherwise_a_gap(self) -> None:
        names = "const Names = { ORDERS: 'Orders' };\n"
        self.assertEqual(self.shown(app("<Stack.Screen name={Names.ORDERS} component={Orders} />", names)),
                         ({"SCREEN /Orders Orders"}, []))
        self.assertEqual(self.shown(app("{all.map((s) => <Stack.Screen name={s.name} component={s.component} />)}")),
                         (set(), ["dynamic_screen s.name"]))

    def test_the_component_is_found_or_left_open(self) -> None:
        for given, wanted in (
            ("component={memo(Orders)}", "Orders"),
            ("component={Kept}", "Kept"),
            ("component={withUser(Orders)}", "withUser"),
            ("component={Inner}", "closure"),  # a navigator made from an object: no function shows it
        ):
            head = "import { memo } from 'react';\nconst Kept = memo(function () { return null; });\n" \
                   "const Inner = createNativeStackNavigator({ screens: {} });\n"
            with self.subTest(given):
                self.assertEqual(self.shown(app(f'<Stack.Screen name="A" {given} />', head))[0], {f"SCREEN /A {wanted}"})
        self.assertEqual(self.shown(app('<Stack.Screen name="A">{(props) => <Orders {...props} />}</Stack.Screen>'))[0],
                         {"SCREEN /A Orders"})

    def test_only_what_the_library_makes_is_a_navigator(self) -> None:
        other = "import { Stack } from './own';\nimport '@react-navigation/native';\n" \
                "export const A = () => <Stack.Screen name='A' component={A} />;\n"
        self.assertEqual(self.shown({"src/A.tsx": other}), (set(), ["unknown_navigator Stack"]))
        self.assertEqual(self.shown({"src/A.tsx": other.replace("import '@react-navigation/native';\n", "")}), (set(), []))
        split = "import { createStackNavigator } from '@react-navigation/stack';\nconst { Navigator, Screen } = createStackNavigator();\n" \
                "function A() {}\nexport const Root = () => <Navigator><Screen name='A' component={A} /></Navigator>;\n"
        self.assertEqual(self.shown({"src/A.tsx": split}), ({"SCREEN /A A"}, []))

    def test_one_component_in_two_navigators_is_one_screen(self) -> None:
        twice = '<Stack.Screen name="Orders" component={Orders} />' * 2
        self.assertEqual(len(self.read(app(twice)).routes), 1)
        self.assertEqual(len(self.read(app('<Stack.Screen name="A" component={Orders} /><Stack.Screen name="A" component={One} />')).routes), 2)

    def test_a_test_file_registers_no_screen(self) -> None:
        self.assertEqual(self.shown({"src/App.test.tsx": app('<Stack.Screen name="A" component={Orders} />')["src/App.tsx"]}), (set(), []))

    def test_screens_and_addresses_of_a_server_are_kept_apart(self) -> None:
        from kagkit.domain.route_map import SCREEN, Binding, Call, Route
        routes = [Route("app", "a.tsx", 1, SCREEN, ("orders",), "A")]
        config = MapConfig({"/": Binding("app")})
        links, gaps, _ = join([Call("app", "a.tsx", 2, "GET", ("orders",)), Call("app", "a.tsx", 3, SCREEN, ("orders",))], routes, config)
        self.assertEqual([x.call.line for x in links], [3])
        self.assertEqual([(g.line, g.reason, g.candidates) for g in gaps], [(2, "no_route", ())])


if __name__ == "__main__":
    unittest.main()
