"""Screens of a React Native app: who shows them, and what leads to them. Nothing is guessed."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.call_graph.sites import HANDED_OVER, parse_code  # noqa: E402
from gungye_wiki.adapters.route_map.native_screens import NativeScreenReader  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.application.map_kb_uc import MapPlan, Translated, translate  # noqa: E402
from gungye_wiki.application.map_uc import RouteMap, build_route_map  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig, join, show_path  # noqa: E402
from scripts.map import make_callers, make_readers  # noqa: E402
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
        from gungye_wiki.domain.route_map import SCREEN, Binding, Call, Route
        routes = [Route("app", "a.tsx", 1, SCREEN, ("orders",), "A")]
        config = MapConfig({"/": Binding("app")})
        links, gaps, _ = join([Call("app", "a.tsx", 2, "GET", ("orders",)), Call("app", "a.tsx", 3, SCREEN, ("orders",))], routes, config)
        self.assertEqual([x.call.line for x in links], [3])
        self.assertEqual([(g.line, g.reason, g.candidates) for g in gaps], [(2, "no_route", ())])


HOOK = "import { useNavigation } from '@react-navigation/native';\n"


class TestMoves(ScreenCase):
    def opened(self, body: str, head: str = HOOK, screen: str = "function Orders({ navigation, route }) {") -> tuple[list[str], list[str]]:
        """("function -> /Screen", ...) and the names of what is not written out."""
        read = self.read({"src/A.tsx": f"{head}export {screen}\n{body}\n}}\n",
                          "src/ref.ts": "import { createNavigationContainerRef } from '@react-navigation/native';\n"
                                        "export const ref = createNavigationContainerRef();\nexport const Names = { ORDER: 'Order' };\n"})
        self.assertEqual({c.verb for c in read.calls} | {g.verb for g in read.gaps}, {"SCREEN"} if read.calls or read.gaps else set())
        return [f"{c.function} -> {show_path(c.path)}" for c in read.calls], [f"{g.function}: {g.reason} {g.detail}" for g in read.gaps]

    def test_a_move_with_a_written_name_leads_to_the_screen(self) -> None:
        for move in (
            "return <List onPress={() => navigation.navigate('Order', { id: 1 })} />;",
            "navigation.push('Order');", "navigation.replace(`Order`);", "navigation?.navigate({ name: 'Order', params: {} });",
            "navigation.getParent()?.navigate('Order');", "const nav = useNavigation<Nav>(); nav.navigate('Order');",
            "const { navigate } = useNavigation(); navigate('Order');", "const { navigate: go } = navigation; go('Order');",
            "navigation.dispatch(StackActions.push('Order'));",
        ):
            with self.subTest(move):
                head = HOOK + "import { StackActions } from '@react-navigation/native';\n"
                self.assertEqual(self.opened(move, head), (["Orders -> /Order"], []))

    def test_it_is_found_through_props_and_a_ref_of_another_file(self) -> None:
        head = HOOK + "import { ref, Names } from './ref';\n"
        self.assertEqual(self.opened("props.navigation.navigate(Names.ORDER); ref.navigate('Order'); ref.current?.navigate('Order');",
                                     head, "function A(props) {"), (["A -> /Order"] * 3, []))
        self.assertEqual(self.opened("open = () => { this.props.navigation.navigate('Order'); }", HOOK, "class A extends Component {"),
                         (["A.open -> /Order"], []))

    def test_a_screen_inside_another_navigator_is_opened_too(self) -> None:
        self.assertEqual(self.opened("navigation.navigate('Shop', { screen: 'Order', params: { screen: 'Lines' } });"),
                         (["Orders -> /Shop", "Orders -> /Order", "Orders -> /Lines"], []))
        self.assertEqual(self.opened("navigation.navigate('Shop', { screen: route.params.next });"),
                         (["Orders -> /Shop"], ["Orders: dynamic_screen route.params.next"]))

    def test_a_value_called_screen_is_no_screen(self) -> None:
        shop = ("import { createNativeStackNavigator } from '@react-navigation/native-stack';\nconst S = createNativeStackNavigator();\n"
                "function Shop() { return null; }\n"
                "export default () => <S.Navigator><S.Screen name='Shop' component={Shop} /></S.Navigator>;\n")
        read = self.read({"src/App.tsx": shop, "src/A.tsx": f"{HOOK}export function A({{ navigation }}) {{\n"
                          "navigation.navigate('Shop', { screen: 'wide' }); }\n"})
        self.assertEqual(([show_path(c.path) for c in read.calls], read.gaps), (["/Shop"], []))

    def test_what_is_not_written_out_is_a_gap(self) -> None:
        self.assertEqual(self.opened("navigation.navigate(route.params.next); navigation.push(ok ? 'A' : 'B'); navigation.navigate(find());"),
                         ([], ["Orders: dynamic_screen route.params.next", "Orders: dynamic_screen ", "Orders: dynamic_screen "]))

    def test_others_have_a_push_too(self) -> None:
        self.assertEqual(self.opened("const all = []; all.push('Order'); history.push('Order'); route.navigate('Order'); text.replace('a', 'b');"),
                         ([], []))
        self.assertEqual(self.opened("{ const navigation = own(); navigation.navigate('Order'); }"), ([], []))


class TestExpo(ScreenCase):
    FILES = {
        "app/_layout.tsx": "import { Stack } from 'expo-router';\nexport default function Layout() { return <Stack><Stack.Screen name='x' /></Stack>; }\n",
        "app/index.tsx": "export default function Home() { return null; }\n",
        "app/(tabs)/orders/index.tsx": "const Orders = () => null;\nexport default Orders;\n",
        "app/(tabs)/orders/[id].tsx": "export { Order as default } from '../../../src/order';\n",
        "app/orders/[id].ios.tsx": "export default function Apple() { return null; }\n",
        "app/docs/[...rest].tsx": "export default function Docs() { return null; }\n",
        "app/help.tsx": "export default memo(() => null);\nimport { memo } from 'react';\n",
        "app/sizes.ts": "export const SMALL = 1;\n",
        "app/+not-found.tsx": "export default function Lost() { return null; }\n",
        "app/pay+api.ts": "export async function POST(request) { return save(); }\nfunction save() {}\n",
        "src/order.tsx": "export function Order() { return null; }\n",
    }

    def test_a_file_is_a_screen_under_its_address(self) -> None:
        self.assertEqual(self.shown(self.FILES), (
            {"SCREEN / Home", "SCREEN /orders Orders", "SCREEN /orders/{} Order", "SCREEN /help closure", "POST /pay POST"},
            ["path_parameter_not_one_part [...rest]"]))
        self.assertEqual({r.handler_file for r in self.read(self.FILES).routes if r.handler == "Order"}, {"src/order.tsx"})
        inside = {f"mobile/src/{name}": source for name, source in self.FILES.items() if name.startswith("app/")}
        self.assertIn("SCREEN /orders Orders", self.shown(inside)[0])

    def test_a_folder_of_that_name_without_the_router_has_no_screens(self) -> None:
        self.assertEqual(self.shown({"web/app/index.tsx": self.FILES["app/index.tsx"], "a.ts": "import 'expo-router';\n"}), (set(), []))

    def test_an_address_leads_to_the_file(self) -> None:
        source = """import { Link, Redirect, router, useRouter } from 'expo-router';
export default function Home({ id, next }) {
  const nav = useRouter();
  const { replace } = useRouter();
  router.push('/orders');
  nav.push(`/orders/${id}?from=home`);
  replace({ pathname: '/(tabs)/orders/[id]', params: { id } });
  router.push(next);
  router.push('../orders');
  history.push('/orders');
  return <><Link href="/orders/7">x</Link><Redirect href="/gone" /><Link href="https://example.com/a">y</Link></>;
}
"""
        read = self.read({**self.FILES, "app/index.tsx": source})
        self.assertEqual([(c.line, c.function, show_path(c.path)) for c in read.calls],
                         [(5, "Home", "/orders"), (6, "Home", "/orders/{}"), (7, "Home", "/orders/{}"), (11, "Home", "/orders/7"), (11, "Home", "/gone")])
        self.assertEqual([(g.line, g.reason, g.detail) for g in read.gaps if g.side == "call"],
                         [(8, "non_literal_path", "next"), (9, "relative_path", "")])
        links, gaps, _ = join(read.calls, read.routes, MapConfig())
        self.assertEqual([(x.call.line, x.route.handler) for x in links], [(5, "Orders"), (6, "Order"), (7, "Order"), (11, "Order")])
        self.assertEqual([(g.reason, g.path) for g in gaps], [("no_route", "/gone")])


class TestNativeModules(ScreenCase):
    def left(self, files: dict[str, str]) -> list[str]:
        return [f"{g.file}:{g.line} {g.function} {g.detail}" for g in self.read(files).gaps if g.reason == "native_module"]

    def test_a_call_that_leaves_javascript_names_the_module(self) -> None:
        source = """import { NativeModules, TurboModuleRegistry } from 'react-native';
import { requireNativeModule } from 'expo-modules-core';
import Scanner from './scanner';
const { Printer, Lamp: Light } = NativeModules;
const Safe = NativeModules.Safe ? NativeModules.Safe : new Proxy({}, {});
const { ring } = NativeModules.Bell;
export function pay(name) {
  Printer.print('x');
  Light.on();
  Safe.open();
  ring();
  Scanner.scan();
  NativeModules.Till.close();
  requireNativeModule('Clock').now();
  NativeModules[name].go();
  Other.print();
}
"""
        files = {"src/pay.ts": source, "src/scanner.ts": "import { TurboModuleRegistry } from 'react-native';\n"
                                                         "export default TurboModuleRegistry.getEnforcing<Spec>('Scanner');\n"}
        self.assertEqual(self.left(files), [f"src/pay.ts:{line} pay {name}" for line, name in (
            (8, "Printer.print"), (9, "Lamp.on"), (10, "Safe.open"), (11, "Bell.ring"), (12, "Scanner.scan"), (13, "Till.close"),
            (14, "Clock.now"), (15, "?.go"))])

    def test_a_name_of_the_same_kind_from_elsewhere_stays_in_javascript(self) -> None:
        source = "import { NativeModules } from './own';\nimport { View } from 'react-native';\nNativeModules.Printer.print();\n"
        self.assertEqual(self.left({"a.ts": source}), [])
        self.assertEqual(self.left({"a.ts": "import { NativeModules } from 'react-native';\n// NativeModules.Printer.print();\n"}), [])


@NEEDS_PARSERS
class TestPresses(unittest.TestCase):
    def test_a_press_leads_to_the_function_that_runs(self) -> None:
        source = "import { Pressable, TextInput as Field } from 'react-native';\nimport { Card } from './card';\nfunction save() {}\n" \
                 "export function A() {\n  return <View>\n    <Pressable onPress={save} />\n    <Pressable onLongPress={save} />\n" \
                 "    <Field onSubmitEditing={save} />\n    <Card onPress={save} />\n    <Pressable style={save} />\n  </View>;\n}\n"
        found = [(s.line, s.unsure) for s in parse_code("A.tsx", source, "tsx").sites if s.name == "save"]
        self.assertEqual(found, [(6, ""), (7, ""), (8, ""), (9, HANDED_OVER)])

    def test_the_text_of_a_button_stands_at_the_request_it_starts(self) -> None:
        for button in ("<Pressable onPress={save}><Text>Order now</Text></Pressable>", '<Button title="Order now" onPress={save} />',
                       '<TouchableOpacity accessibilityLabel="Order now" onLongPress={save}><Icon /></TouchableOpacity>'):
            source = "export function A() {\n  const save = () => { fetch('/orders', { method: 'POST' }); };\n  return " + button + ";\n}\n"
            with self.subTest(button):
                self.assertEqual([c.said for c in TsCallReader().read("app", {"A.tsx": source}, MapConfig()).calls], [(("A.tsx", "Order now"),)])


@NEEDS_PARSERS
class TestFromButtonToServer(unittest.TestCase):
    def drawn(self, files: dict[str, str]) -> tuple[RouteMap, Translated]:
        """What the readers found, and the rows' input made of it."""
        with tempfile.TemporaryDirectory() as folder:
            for name, source in files.items():
                (Path(folder) / name).parent.mkdir(exist_ok=True)
                (Path(folder) / name).write_text(source, encoding="utf-8")
            readers, callers = make_readers(), make_callers()
            found = build_route_map([("app", folder)], LocalSourceTree(), readers, MapConfig(), callers=callers, call_sources=("app",))
        plan = MapPlan({"app": (None, "c0")}, MapConfig(), frozenset(), {})  # type: ignore[dict-item]
        return found, translate(found, plan, readers, {"app": "no server here"}, callers=callers)

    def test_what_is_open_is_told_as_a_gap_of_a_screen(self) -> None:
        files = app('<Stack.Screen name="Orders" component={Orders} />')
        files["src/orders.tsx"] = "export function Orders({ navigation, route }) {\n  navigation.navigate('Gone');\n" \
                                  "  navigation.navigate(route.params.next);\n  navigation.navigate('Orders');\n}\n"
        _, done = self.drawn(files)
        self.assertTrue(done.balanced)
        self.assertEqual([(g.reason, g.key.path, g.raw) for g in done.map.gaps if g.kind == "screen"],
                         [("no-route", "/Gone", "app"), ("url-dynamic", "", "route.params.next")])
        self.assertEqual([(x.template, x.exact, x.caller.qualname) for x in done.map.links], [("/Orders", True, "Orders")])
        self.assertEqual([(r.method, r.template, r.handler.qualname) for r in done.map.routes], [("SCREEN", "/Orders", "Orders")])
        self.assertEqual(done.map.indexes[0].coverage["routes"], "partial")  # screens say nothing of a server beside them

    def test_a_native_call_is_a_gap_with_the_name_of_the_module(self) -> None:
        _, done = self.drawn({"src/pay.ts": "import { NativeModules } from 'react-native';\nexport function pay() {\n"
                                            "  NativeModules.Printer.print();\n  NativeModules.Till.open();\n}\n"})
        self.assertTrue(done.balanced)
        self.assertEqual([(g.kind, g.reason, g.raw, g.at.qualname, g.line) for g in done.map.gaps if g.kind == "native"],
                         [("native", "target-not-indexed", "Printer.print", "pay", 3), ("native", "target-not-indexed", "Till.open", "pay", 4)])

    def test_the_order_button_leads_over_the_screen_to_the_address(self) -> None:
        files = app('<Stack.Screen name="Orders" component={Orders} /><Stack.Screen name="Order" component={One} />')
        files["src/orders.tsx"] = """import { Pressable } from 'react-native';
import { send } from './api';
export function Orders({ navigation }) {
  const open = () => navigation.navigate('Order');
  return <Pressable onPress={open} />;
}
export function Order() {
  const pay = () => send();
  return <Pressable onPress={pay} />;
}
"""
        files["src/api.ts"] = "export function send() { return fetch('/orders', { method: 'POST' }); }\n"
        found, _ = self.drawn(files)
        calls = {(ref.from_qualname, ref.target[1]) for facts in found.facts["app"].values() for f in facts for ref in f.refs if ref.target}
        self.assertLessEqual({("Orders", "Orders.open"), ("Order", "Order.pay"), ("Order.pay", "send")}, calls)
        self.assertEqual([(x.call.function, show_path(x.route.path), x.route.handler) for x in found.links], [("Orders.open", "/Order", "Order")])
        self.assertEqual([(c.function, c.verb) for c in found.requests if c.verb != "SCREEN"], [("send", "POST")])


if __name__ == "__main__":
    unittest.main()
