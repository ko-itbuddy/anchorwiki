"""MongoDB collections that the code names through Mongoose: who reads and who changes them."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
from tests import sourced  # noqa: E402

from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.table_access.mongoose_names import collection_of  # noqa: E402
from gungye_wiki.domain.db_schema import TableName  # noqa: E402
from gungye_wiki.domain.table_access import (  # noqa: E402
    MONGO_BASE,
    Access,
    NamedAt,
    NamedTable,
    Spot,
    TableUse,
    join,
    own_tables,
)
from scripts import add_source, answer, build, ddl, fetch, init, map as draw_map, query, record  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_table_access_ts import needs_parsers  # noqa: E402

AT = NamedAt("a.ts", 1, 1)
SPOT = Spot("a.ts", "f", "function", (1, 1), 1, 1)
LOAD = 'import mongoose, { Schema, model, models, createConnection } from "mongoose";\n'
ORDER = LOAD + 'export const Order = model("Order", new Schema({ status: String }));\n'


class Reads(unittest.TestCase):
    def links(self, files: dict[str, str], at: str | None = "f") -> set[str]:
        from gungye_wiki.adapters.table_access.mongoose import MongooseReader

        self.found = found = MongooseReader().read(files)
        self.assertEqual(found.unread, {})
        self.gaps = sorted(u.raw for u in found.unsure if at is None or u.spot.qualname == at)
        return {f"{a.rel} {a.table.name}" for a in found.accesses if at is None or a.spot.qualname == at}

    def one(self, body: str, models_file: str = ORDER) -> set[str]:
        """What `f` does, with the model `Order` in a file of its own."""
        return self.links({"m.ts": models_file, "a.ts": 'import { Order } from "./m";\nexport async function f(x: any) {\n' + body + "\n}\n"})


@needs_parsers
class TestTheNameOfACollection(Reads):
    def named(self, before: str, definition: str) -> set[str]:
        return self.links({"a.ts": f"{LOAD}{before}\nconst M = {definition};\nexport function f() {{ return M.find(); }}\n"})

    def test_the_first_that_is_given(self) -> None:
        for before, definition, wanted in (
            ("", 'model("Order", new Schema({}, { collection: "a" }), "b")', "b"),
            ("", 'model("Order", new Schema({}, { collection: "a" }))', "a"),
            ('const s = new Schema({});\ns.set("collection", "c");', 'model("Order", s)', "c"),
            ('const s = new mongoose.Schema<IOrder>({});\nconst NAMES = { orders: "d" };', 'mongoose.model<IOrder>("Order", s, NAMES.orders)', "d"),
            ('const base = { collection: "e" };', 'model("Order", new Schema({}, { timestamps: true, ...base }))', "e"),
            ('const { Schema: S } = mongoose;', 'model("Order", new S({}), undefined)', "orders"),
            ('const s = mongoose.Schema({}, { collection: "f" });', 'mongoose.model("Order", s)', "f"),
        ):
            with self.subTest(definition):
                self.assertEqual((self.named(before, definition), self.gaps), ({f"reads {wanted}"}, []))

    def test_the_rule_says_which_model_it_named(self) -> None:
        for model, wanted in (("Order", "orders"), ("Person", "people"), ("Category", "categories"), ("Equipment", "equipment")):
            with self.subTest(model):
                self.assertEqual(self.named("", f'model("{model}", new Schema({{}}))'), {f"reads {wanted}"})
                self.assertEqual([(t.table.name, t.at.by_default) for t in self.found.named], [(wanted, model)])
        self.named("", 'model("Order", new Schema({}), "orders")')
        self.assertEqual([t.at.by_default for t in self.found.named], [""])

    def test_the_rule_of_the_application(self) -> None:
        self.assertEqual(self.named("mongoose.pluralize(null);", 'model("Order", new Schema({}))'), {"reads Order"})
        self.assertEqual(self.named("mongoose.pluralize(my);", 'model("Order", new Schema({}))'), set())
        self.assertEqual(self.gaps, ["Order"])
        self.assertEqual(self.named("mongoose.pluralize(my);", 'model("Order", new Schema({}), "o")'), {"reads o"})

    def test_what_the_code_does_not_prove_is_a_gap(self) -> None:
        for before, definition in (
            ("const name = process.env.C;", 'model("Order", new Schema({}), name)'),
            ("", 'model("Order", new Schema({}, { collection: pick() }))'),
            ("const options = load();", 'model("Order", new Schema({}, options))'),
            ('import { s } from "shared-schemas";', 'model("Order", s)'),
            ('let name = "a";\nname = "b";', 'model("Order", new Schema({}), name)'),
            ('const s = new Schema({}, { collection: "a" });\ns.set("collection", "b");', 'model("Order", s)'),
            ('const s = new Schema({});\ns.set(key, "a");', 'model("Order", s)'),
            ('const o = { collection: "a" };\no.collection = pick();', 'model("Order", new Schema({}, o))'),
            ('let o = {};\no = load();', 'model("Order", new Schema({}, o))'),
        ):
            with self.subTest(before + definition):
                self.assertEqual((self.named(before, definition), self.gaps, self.found.named), (set(), ["Order"], []))

    def test_a_model_nobody_uses_still_says_its_gap(self) -> None:
        self.links({"a.ts": LOAD + 'export const M = model("Order", new Schema({}), process.env.C);\n'}, None)
        self.assertEqual(self.gaps, ["Order"])


@needs_parsers
class TestWhereAModelComesFrom(Reads):
    def test_the_usual_forms(self) -> None:
        made = 'new Schema({})'
        for models_file, use in (
            (LOAD + f'export const Order = models.Order || model("Order", {made});\n', 'import { Order } from "./m";'),
            (LOAD + f'const s = {made};\nexport default (mongoose.models.Order as any) ?? mongoose.model("Order", s);\n', 'import Order from "./m";'),
            (LOAD + f'export const Order = (mongoose.models && mongoose.models.Order) || model("Order", {made});\n', 'import { Order } from "./m";'),
            (ORDER, 'import * as M from "./m";\nconst Order = M.Order;'),
            (ORDER, 'import { models } from "mongoose";\nconst Order = models.Order;'),
            (ORDER, 'import mongoose from "mongoose";\nconst Order = mongoose.model("Order");'),
            (ORDER, 'import mongoose from "mongoose";\nconst { Order } = mongoose.models;'),
            (LOAD + f'export let Order: any;\nOrder = model("Order", {made});\n', 'import { Order } from "./m";'),
        ):
            with self.subTest(use):
                files = {"m.ts": models_file, "a.ts": f"{use}\nexport function f() {{ return Order.find(); }}\n"}
                self.assertEqual((self.links(files), self.gaps), ({"reads orders"}, []))

    def test_through_a_file_that_only_passes_it_on(self) -> None:
        files = {
            "db/order.ts": ORDER,
            "db/index.ts": 'export * from "./order";\nexport { Order as Purchase } from "./order";\n',
            "a.ts": 'import { Order, Purchase } from "./db";\nexport function f() { Order.find(); Purchase.deleteMany({}); }\n',
        }
        self.assertEqual(self.links(files), {"reads orders", "deletes orders"})

    def test_a_connection_of_its_own(self) -> None:
        made = LOAD + 'const db = createConnection("x");\nexport const Order = db.model("Order", new Schema({}));\n'
        self.assertEqual(self.one("await Order.find();", made), {"reads orders"})
        self.assertEqual(self.one('await db.model("Order").find();', made), set())  # `db` is not known here

    def test_two_connections_with_one_collection_are_not_told_apart(self) -> None:
        two = LOAD + ('const a = createConnection("a");\nconst b = createConnection("b");\n'
                      'export const Order = a.model("Order", new Schema({}));\n'
                      'export const Old = b.model("Old", new Schema({}), "orders");\n'
                      'export const Item = b.model("Item", new Schema({}));\n')
        self.links({"m.ts": two, "a.ts": 'import { Order, Old, Item } from "./m";\nexport function f() { Order.find(); Old.deleteMany({}); Item.find(); }\n'})
        self.assertEqual({f"{a.rel} {a.table.name}" for a in self.found.accesses}, {"reads items"})
        self.assertEqual(self.gaps, ["two connections have a collection orders"] * 2)
        self.assertEqual([t.table.name for t in self.found.named], ["items"])

    def test_two_models_with_one_name(self) -> None:
        files = {
            "one.ts": ORDER,
            "two.ts": LOAD + 'export const Order = model("Order", new Schema({}), "old_orders");\n',
            "a.ts": 'import mongoose from "mongoose";\nexport function f() { mongoose.model("Order").find(); }\n',
        }
        self.assertEqual((self.links(files), self.gaps), (set(), ["Order: more than one model has this name"]))

    def test_a_model_that_comes_from_outside(self) -> None:
        files = {"a.ts": 'import { Model } from "mongoose";\nexport class S {\n  constructor(private readonly orders: Model<Order>) {}\n'
                         "  f() { return this.orders.deleteMany({}); }\n}\n"}
        self.assertEqual((self.links(files, "S.f"), self.gaps), (set(), ["model given from outside"]))

    def test_a_method_of_a_schema(self) -> None:
        files = {"a.ts": LOAD + 'const s = new Schema({});\ns.statics.drop = function drop() { return this.deleteMany({}); };\nmodel("Order", s);\n'}
        self.assertEqual((self.links(files, None), self.gaps), (set(), ["deleteMany() on this in a method of a schema"]))

    def test_a_model_that_is_taken_first_and_made_only_then(self) -> None:
        made = LOAD + ('let M: any;\ntry { M = mongoose.model("Order"); } catch { M = mongoose.model("Order", new Schema({})); }\n'
                       'export default M;\n')
        files = {"m.ts": made, "a.ts": 'import O from "./m";\nexport function f() { O.deleteMany({}); }\n'}
        self.assertEqual((self.links(files), self.gaps), ({"deletes orders"}, []))

    def test_a_class_that_a_schema_loads(self) -> None:
        files = {"a.ts": LOAD + 'class C { static wipe() { return (this as any).deleteMany({}); } }\nconst s = new Schema({});\ns.loadClass(C);\nmodel("Order", s);\n'}
        self.assertEqual((self.links(files, None), self.gaps), (set(), ["deleteMany() on this in a method of a schema"]))

    def test_code_that_goes_in_circles_or_very_far_ends(self) -> None:
        circle = LOAD + "let a: any = b.c;\nlet b: any = a.d;\nexport function f() { a.x.find(); b.e.count(); a.find(); }\n"
        chain = LOAD + "export function f(x: any) { x" + ".a()" * 600 + ".count(); }\n"
        for source in (circle, chain):
            self.assertEqual((self.links({"a.ts": source}), self.gaps), (set(), []))

    def test_nothing_without_mongoose(self) -> None:
        self.assertEqual(self.links({"a.ts": "export function f(x: any) { x.find(); x.save(); x.deleteMany(); }\n"}), set())
        self.assertEqual((self.gaps, self.found.files), ([], 0))


@needs_parsers
class TestWhatACallDoes(Reads):
    def test_each_word_once(self) -> None:
        for words, wanted in (
            ("find findOne findById exists count countDocuments estimatedDocumentCount distinct aggregate findAndCount", {"reads"}),
            ("create insertMany insertOne", {"creates"}),
            ("updateOne updateMany replaceOne findOneAndUpdate findByIdAndUpdate findOneAndReplace update", {"updates"}),
            ("deleteOne deleteMany findOneAndDelete findByIdAndDelete remove findOneAndRemove findByIdAndRemove", {"deletes"}),
            ("bulkSave", {"writes"}),
        ):
            for word in words.split():
                with self.subTest(word):
                    given = "[]" if word == "aggregate" else "x, {}"
                    self.assertEqual(self.one(f"await Order.{word}({given});"), {f"{rel} orders" for rel in wanted})
                    self.assertEqual(self.gaps, [])

    def test_a_word_that_is_not_in_the_table_says_nothing(self) -> None:
        self.assertEqual(self.one("Order.translateAliases(x); Order.schema.index({}); x.find();"), set())

    def test_an_upsert_also_creates(self) -> None:
        self.assertEqual(self.one("await Order.updateOne({}, x, { upsert: true });"), {"updates orders", "creates orders"})
        self.assertEqual(self.one("await Order.findOneAndUpdate({}, x, { upsert: false, new: true });"), {"updates orders"})
        self.assertEqual(self.one("await Order.find().updateOne(x).setOptions({ upsert: true });"),
                         {"reads orders", "updates orders", "creates orders"})
        for options in ("x", "OPTIONS", "{ ...x }", "{ upsert: x }"):
            with self.subTest(options):
                body = f"const OPTIONS = {{ new: true }}; await Order.updateMany({{}}, {{}}, {options});"
                self.assertEqual(self.one(body), {"updates orders"})
                self.assertEqual([a.why for a in self.found.accesses], ["options from a variable: it may also create"])

    def test_an_update_that_marks_a_deletion(self) -> None:
        for update, said in (
            ("{ deletedAt: new Date() }", "updateOne deletedAt"),
            ("{ $set: { deletedAt: null } }", "updateOne deletedAt = null"),
            ("{ $unset: { deletedAt: 1 } }", "updateOne deletedAt = null"),
            ("[{ $set: { isDeleted: true } }]", "updateOne isDeleted"),
            ("{ status: 'x' }", "updateOne"),
        ):
            with self.subTest(update):
                self.one(f"await Order.updateOne({{ _id: x }}, {update});")
                self.assertEqual([a.said for a in self.found.accesses], [said])

    def test_the_chain_of_a_query(self) -> None:
        self.assertEqual(self.one("await Order.where('a').equals(x).deleteMany();"), {"deletes orders"})
        self.assertEqual(self.one("let q = Order.find(); q = q.sort('a'); await q.deleteMany();"), {"reads orders", "deletes orders"})
        self.assertEqual(self.one("await Order.collection.deleteMany({}); await Order.collection.drop();"), {"deletes orders"})
        # What came back from the database is no query.
        self.assertEqual(self.one("(await Order.find()).remove(1); (await Order.find().exec()).count(); Order.find().exec().then(r => r.remove(1));"),
                         {"reads orders"})

    def test_a_function_that_only_reads_changes_nothing(self) -> None:
        body = "const all = await Order.find().lean(); all.find((o) => o); return Order.countDocuments();"
        self.assertEqual(self.one(body), {"reads orders"})

    def test_a_list_of_operations(self) -> None:
        body = ("await Order.bulkWrite([{ insertOne: { document: x } }, { updateOne: { filter: x, update: x, upsert: true } },"
                " { deleteMany: { filter: x } }]);")
        self.assertEqual(self.one(body), {"creates orders", "updates orders", "deletes orders"})
        for body in ("await Order.bulkWrite(x);", "await Order.bulkWrite(x.map((o) => o));", "await Order.bulkWrite([x]);"):
            with self.subTest(body):
                self.assertEqual(self.one(body), {"writes orders"})

    def test_a_pipeline_names_collections(self) -> None:
        body = ('await Order.aggregate([{ $match: x }, { $lookup: { from: "customers", pipeline: [{ $unionWith: "leads" }] } },'
                ' { $graphLookup: { from: "staff" } }, { $facet: { a: [{ $unionWith: { coll: "items" } }] } },'
                ' { $merge: { into: "totals" } }]);')
        self.assertEqual(self.one(body), {"reads orders", "reads customers", "reads leads", "reads staff", "reads items", "writes totals"})
        self.assertEqual(self.gaps, [])
        self.assertEqual(self.one('await Order.aggregate([{ $out: "report" }]);'), {"reads orders", "writes report"})
        chained = 'await Order.aggregate().match(x).lookup({ from: "customers" }).unionWith("leads").out("report");'
        self.assertEqual(self.one(chained), {"reads orders", "reads customers", "reads leads", "writes report"})

    def test_a_pipeline_that_is_not_in_the_code(self) -> None:
        rest = "aggregate(): the pipeline is no literal"
        for body in ("await Order.aggregate(x);", "await Order.aggregate([{ $match: x }, x]);", "await Order.aggregate().append(x);",
                     "await Order.aggregate([{ $lookup: { from: x } }]);", 'await Order.aggregate([{ $out: { db: "a", coll: "b" } }]);'):
            with self.subTest(body):
                self.assertEqual((self.one(body), self.gaps), ({"reads orders"}, [rest]))

    def test_populate_follows_the_ref_of_the_path(self) -> None:
        made = LOAD + (
            'const Item = new Schema({ product: { type: Schema.Types.ObjectId, ref: "Product" } });\n'
            'const s = new Schema({ customer: { type: Schema.Types.ObjectId, ref: "Customer" }, items: [Item], tags: [{ type: String, ref: "Tag" }] });\n'
            's.virtual("notes", { ref: "Note", localField: "_id", foreignField: "order" });\n'
            'export const Order = model("Order", s);\n'
            'model("Customer", new Schema({})); model("Product", new Schema({})); model("Tag", new Schema({})); model("Note", new Schema({}));\n')
        for body, read in (
            ('await Order.find().populate("customer");', {"customers"}),
            ('await Order.findById(x).populate("customer tags").exec();', {"customers", "tags"}),
            ('await Order.find().populate({ path: "items.product" });', {"products"}),
            ('await Order.find().populate(["notes", { path: "customer" }]);', {"notes", "customers"}),
            ('const o = await Order.findById(x); await o.populate("customer");', {"customers"}),
            ('await Order.populate(x, { path: "customer" });', {"customers"}),
        ):
            with self.subTest(body):
                got = self.one(body, made)
                self.assertEqual(self.gaps, [])
                self.assertLessEqual({f"reads {name}" for name in read}, got)
                self.assertEqual(got - {"reads orders"}, {f"reads {name}" for name in read})
        for body, gap in (
            ('await Order.find().populate("owner");', 'populate(): no ref of the path owner in the schema'),
            ("await Order.find().populate(x);", "populate(): a path from a variable"),
        ):
            with self.subTest(body):
                self.assertEqual((self.one(body, made), self.gaps), ({"reads orders"}, [gap]))


class TestTheNameByTheRule(unittest.TestCase):
    def test_names_get_their_plural(self) -> None:
        wanted = {
            "Order": "orders", "Person": "people", "Category": "categories", "Day": "days", "Box": "boxes",
            "UserProfile": "userprofiles", "Woman": "women", "Human": "humans", "Child": "children",
            "Index": "indexes", "Matrix": "matrixes", "Knife": "knives", "Half": "halves", "Leaf": "leafs",
            "Alias": "aliases", "Analysis": "analyses", "Datum": "data", "Mouse": "mice", "Goose": "geese",
            "Orders": "orders", "Bus": "buses", "Quiz": "quizzes", "Potato": "potatoes", "Axis": "axes",
        }
        self.assertEqual({name: collection_of(name) for name in wanted}, wanted)

    def test_what_has_no_plural(self) -> None:
        wanted = {
            "Equipment": "equipment", "Status": "status", "News": "news", "Series": "series",
            "Log2": "log2", "Order_": "order_", "주문": "주문", "system.profile": "system.profile",
        }
        self.assertEqual({name: collection_of(name) for name in wanted}, wanted)


class TestACollectionIsNoTable(unittest.TestCase):
    def test_a_collection_is_never_a_defined_table_of_its_name(self) -> None:
        name = TableName("", "orders")
        own = own_tables("api", [NamedTable(name, AT, base=MONGO_BASE)], [("db", "shop", "orders")])
        links, gaps = join(TableUse([Access(SPOT, "reads", name, MONGO_BASE, AT)]), {}, [("db", "shop", "orders")], own)
        self.assertEqual([(link.table, link.exact) for link in links], [(("code.api", "mongodb", "orders"), True)])
        self.assertEqual(gaps, [])
        self.assertEqual([(t.engine, t.among) for t in own.shown.values()], [("MongoDB", ())])

    def test_the_two_kinds_do_not_share_a_name(self) -> None:
        name = TableName("", "orders")
        named = [NamedTable(TableName("shop", "orders"), AT), NamedTable(name, AT, base=MONGO_BASE), NamedTable(name, AT)]
        own = own_tables("api", named, [])
        self.assertEqual(sorted(own.shown), [("code.api", "mongodb", "orders"), ("code.api", "shop", "orders")])
        uses = [Access(SPOT, "reads", name, MONGO_BASE, AT), Access(SPOT, "writes", name, named=AT)]
        links, _ = join(TableUse(uses), {}, [], own)
        self.assertEqual([link.table[1] for link in links], ["mongodb", "shop"])


UNKNOWN_SAVE = "save() on an object of unknown origin"
KEEPS = "the schema is changed by the code: a delete may keep the document"


@needs_parsers
class TestDocuments(Reads):
    def test_what_a_document_does_depends_on_where_it_came_from(self) -> None:
        for body, wanted in (
            ("const o = new Order(x); await o.save();", {"creates"}),
            ("await new Order(x).save();", {"creates"}),
            ("const o = await Order.findOne(x); o.status = 1; await o.save();", {"reads", "updates"}),
            ("let o; o = await Order.findById(x).populate('a').exec(); await o!.save({ session: x });", {"reads", "updates"}),
            ("const o = await Order.create(x); await o.save();", {"creates", "updates"}),
            ("const o = await Order.findById(x); await o.deleteOne();", {"reads", "deletes"}),
            ("(await Order.findById(x)).remove();", {"reads", "deletes"}),
            ("const o = await new Order(x).save(); await o.deleteOne();", {"creates", "deletes"}),
            ("const o = await Order.findById(x); await o.updateOne({ deletedAt: new Date() });", {"reads", "updates"}),
        ):
            with self.subTest(body):
                got = self.one(body, LOAD + 'export const Order = model("Order", new Schema({ a: { ref: "Order" } }));\n')
                self.assertEqual((got, self.gaps), ({f"{rel} orders" for rel in wanted}, []))

    def test_a_document_known_by_its_type_only_is_written(self) -> None:
        made = ('import { Schema, model, HydratedDocument } from "mongoose";\nexport interface IOrder { a: string }\n'
                'export type OrderDoc = HydratedDocument<IOrder>;\nexport const Order = model<IOrder>("Order", new Schema<IOrder>({}));\n')
        for imports, declared in (
            ('import { HydratedDocument } from "mongoose";\nimport type { IOrder } from "./m";', "HydratedDocument<IOrder>"),
            ('import { OrderDoc } from "./m";', "OrderDoc"),
        ):
            for word in ("save", "deleteOne"):
                with self.subTest(f"{declared} {word}"):
                    files = {"m.ts": made, "a.ts": f"{imports}\nexport async function f(o: {declared}) {{ await o.{word}(); }}\n"}
                    self.assertEqual((self.links(files), self.gaps), ({"writes orders"}, []))

    def test_a_document_of_unknown_origin_is_a_gap(self) -> None:
        for body in (
            "await x.save();",
            "for (const o of await Order.find()) await o.save();",
            "let o = await Order.findOne(x); if (!o) o = new Order(); await o.save();",
            "const o = await Order.findById(x).lean(); await o.save();",
            "const [o] = await Order.create([x]); await o.save();",
        ):
            with self.subTest(body):
                got = self.one(body)
                self.assertEqual(self.gaps, [UNKNOWN_SAVE])
                self.assertFalse({"updates orders", "writes orders"} & got)

    def test_save_in_a_file_without_models_says_nothing(self) -> None:
        files = {"m.ts": ORDER, "a.ts": "export async function f(form: any) { await form.save(); form.remove(); }\n"}
        self.assertEqual((self.links(files), self.gaps), (set(), []))


@needs_parsers
class TestASchemaThatChangesDeletes(Reads):
    def deletes(self, before: str, body: str = "await Order.deleteMany({});") -> tuple[set[str], list[str]]:
        made = f'{LOAD}{before}\nexport const Order = model("Order", s);\n'
        links = self.one(body, made)
        return links, [a.why for a in self.found.accesses if a.why]

    def test_a_delete_may_keep_the_document(self) -> None:
        for before in (
            'const s = new Schema({});\ns.pre("deleteMany", function () {});',
            'const s = new Schema({});\ns.pre(["save", "findOneAndDelete"], function () {});',
            'const s = new Schema({});\ns.pre(/delete|update/i, function () {});',
            'const s = new Schema({}).pre("deleteOne", function () {});',
            'import mongooseDelete from "mongoose-delete";\nconst s = new Schema({});\ns.plugin(mongooseDelete, {});',
            'import { softDeletePlugin } from "./plugins";\nconst s = new Schema({});\ns.plugin(softDeletePlugin);',
            'import keep from "soft-delete-plugin";\nconst s = new Schema({});\nmongoose.plugin(keep);',
        ):
            with self.subTest(before):
                self.assertEqual(self.deletes(before), ({"writes orders"}, [KEEPS]))

    def test_other_hooks_and_plugins_change_no_delete(self) -> None:
        for before in (
            'const s = new Schema({});\ns.pre("save", function () {});\ns.pre(/^find/, function () {});',
            'const s = new Schema({});\ns.post("deleteMany", function () {});',
            'import paginate from "mongoose-paginate";\nconst s = new Schema({});\ns.plugin(paginate);',
        ):
            with self.subTest(before):
                self.assertEqual(self.deletes(before), ({"deletes orders"}, []))


@needs_parsers
class TestTheOldForm(Reads):
    OLD = 'const mongoose = require("mongoose");\nconst Order = mongoose.model("Order", {});\nOrder.deleteMany({});\n'

    def test_is_said_beside_what_was_read(self) -> None:
        self.links({"m.ts": ORDER + "Order.find();\n", "old.js": self.OLD}, None)
        self.assertEqual(self.gaps, ["mongoose is loaded with require: the file is not read"])

    def test_counts_as_a_place_when_nothing_was_read(self) -> None:
        from gungye_wiki.adapters.table_access.mongoose import MongooseReader

        self.assertEqual((self.links({"old.js": self.OLD}, None), self.gaps), (set(), []))
        self.assertEqual(MongooseReader().count_sites({"old.js": self.OLD, "a.js": "x.find(1); x.deleteMany();"}), 1)


MONGO = "table.code.api/mongodb/orders"
SERVICE = '''import { Order } from "./order";

export async function place(x) {
  await new Order(x).save();
  await Order.create(x);
}

export async function show(x) {
  return Order.findById(x).lean();
}

export async function sweep() {
  await Order.deleteMany({});
}
'''
MODEL = '''import mongoose from "mongoose";

const OrderSchema = new mongoose.Schema({ status: String });
export const Order = mongoose.models.Order || mongoose.model("Order", OrderSchema);
export const Archive = mongoose.model("Archive", OrderSchema, process.env.ARCHIVE);

export async function drop() {
  await Archive.deleteMany({});
}
'''
DAO = '''import org.springframework.jdbc.core.JdbcTemplate;
class Dao {
  JdbcTemplate jdbc;
  void add() { jdbc.update("INSERT INTO orders (id) VALUES (1)"); }
}
'''
ENTITY = '''package shop;
import jakarta.persistence.*;
@Entity
@Table(name = "orders")
class Order { @Id Long id; }
'''
SQL = "CREATE TABLE orders (id INT);\n"


@needs_parsers
class TestCollectionsInAKnowledgeBase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = self.root / "kb"
        self.assertEqual(run(init.main, "--kb", str(self.kb), "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)

    def source(self, name: str, files: dict[str, str], settings: dict | None = None) -> None:
        (self.root / name).mkdir()
        git(self.root / name, "init", "-b", "main")
        commit(self.root / name, files)
        done = run(add_source.main, name, f"../{name}", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                   "--settings", json.dumps(settings or {}))
        self.assertEqual(done[0], 0, done)

    def draw(self) -> str:
        done = run(ddl.main, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        return done[1]

    def rows(self):
        return WikiCodec().read(str(self.kb / "dumps"))

    def nodes(self, kind: str) -> dict[str, dict]:
        return {n["id"]: n for n in self.rows().table("node") if n["type"] == kind}

    def uses(self) -> set[tuple[str, str, str]]:
        return {(e["src"].split("::")[-1], e["rel"], e["dst"]) for e in self.rows().table("edge")
                if e["rel"] in ("reads", "writes", "creates", "updates", "deletes")}

    def test_a_collection_is_asked_for_as_a_table_is(self) -> None:
        self.source("api", {"src/order.ts": MODEL, "src/service.ts": SERVICE})
        self.draw()
        for command in (fetch.main, build.main):
            self.assertEqual(run(command, "--kb", str(self.kb))[0], 0)
        for command, table, collections in (
            (answer.main, "orders 테이블은 누가 바꾸나?", ("orders 컬렉션은 누가 바꾸나?", "orders collection 은 누가 바꾸나?")),
            (query.main, "who changes the orders table?", ("who changes the orders collection?",)),
            (query.main, "what is written to the orders table?", ("what is written to the orders collection?",)),
        ):
            expected = self.relations(command, table)
            self.assertTrue(any("sweep" in line for line in expected), expected)
            for question in collections:
                with self.subTest(question):
                    self.assertEqual(self.relations(command, question), expected)

    def relations(self, command, question: str) -> list[str]:  # noqa: ANN001
        """The lines of the list of relations in the answer."""
        done = run(command, question, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        lines = done[1].splitlines()
        start = next((at for at, line in enumerate(lines) if f"`{MONGO}`** " in line or f"{MONGO} (table)" in line and "relation(s)" in line), None)
        if start is None:
            return []
        end = next((at for at in range(start + 1, len(lines)) if not lines[at].startswith("  " if command is answer.main else "    ")), len(lines))
        return lines[start:end]

    def test_who_changes_a_collection(self) -> None:
        self.source("api", {"src/order.ts": MODEL, "src/service.ts": SERVICE})
        self.draw()
        table = self.nodes("table")[MONGO]
        self.assertEqual((table["label"], table["summary"]), ("orders", "Collection orders: MongoDB 컬렉션, 이름은 코드에 적힌 것"))
        self.assertEqual(json.loads(table["attrs_json"]), {"database": "모름", "schema": "모름", "engine": "MongoDB"})
        self.assertEqual(self.uses(), {("place", "creates", MONGO), ("show", "reads", MONGO), ("sweep", "deletes", MONGO)})
        self.assertEqual([json.loads(g["attrs_json"])["raw"] for g in self.nodes("gap").values()], ["Archive"])
        before = [p.read_bytes() for p in sorted((self.kb / "dumps").iterdir())]
        self.draw()
        self.assertEqual([p.read_bytes() for p in sorted((self.kb / "dumps").iterdir())], before)
        for command in (fetch.main, build.main):
            self.assertEqual(run(command, "--kb", str(self.kb))[0], 0)
        for command in (query.main, answer.main):
            shown = run(command, "--kb", str(self.kb), "orders 테이블은 누가 바꾸나?")[1]
            self.assertIn("src/service.ts", shown)
            self.assertIn("sweep", shown)
        gaps = run(draw_map.main, "--kb", str(self.kb), "--gaps")[1]
        self.assertIn("Archive", gaps)
        touched = run(ddl.main, "--kb", str(self.kb), "--touched-by", "sweep")[1]
        self.assertIn(f"deletes {MONGO}", touched)
        self.assertIn("src/service.ts:13", touched)

    def test_a_collection_and_a_table_of_one_name_stay_apart(self) -> None:
        self.source("api", {"src/order.ts": MODEL, "src/service.ts": SERVICE, "src/Dao.java": DAO})
        self.source("db", {"V1__a.sql": SQL}, {"ddl": {"schema": "shop", "dialect": "mysql"}})
        self.draw()
        self.assertEqual(sorted(self.nodes("table")), [MONGO, "table.db/shop/orders"])
        self.assertEqual({dst for who, _, dst in self.uses() if who != "Dao.add()"}, {MONGO})
        self.assertNotIn(MONGO, {dst for who, _, dst in self.uses() if who == "Dao.add()"})

    def test_a_binding_of_the_sql_database_keeps_the_collections(self) -> None:
        self.source("api", {"src/order.ts": MODEL, "src/service.ts": SERVICE, "src/Dao.java": DAO})
        self.source("db", {"V1__a.sql": SQL}, {"ddl": {"schema": "shop", "dialect": "mysql"}})
        self.draw()
        gap = next(i for i, g in self.nodes("gap").items() if json.loads(g["attrs_json"]).get("base") == "db:default")
        attrs = {"client": "api", "base": "db:default", "server": "db", "schema": "shop"}
        row = {"origin": "agent", "confidence": "heuristic", "id": "bind.api/db%3Adefault", "type": "binding", "label": "db:default", "summary": "", "attrs_json": json.dumps(attrs)}
        done = run(record.main, "node", "--kb", str(self.kb), "--gap", gap, "--json", json.dumps(row), *sourced.of_gap(self.kb, gap))
        self.assertEqual(done[0], 0, done)
        self.draw()
        self.assertEqual({dst for who, _, dst in self.uses() if who == "Dao.add()"}, {"table.db/shop/orders"})
        self.assertEqual({dst for who, _, dst in self.uses() if who != "Dao.add()"}, {MONGO})
        self.assertIn(MONGO, self.nodes("table"))

    def test_without_mongoose_nothing_is_set_up(self) -> None:
        self.source("api", {"src/a.ts": 'export function f(x) { return x.find(); }\n'})
        self.assertNotIn("tables", self.draw().replace("tables not read: no definitions registered", ""))

    def test_a_file_that_loads_it_with_require_is_said(self) -> None:
        old = 'const mongoose = require("mongoose");\nconst Order = mongoose.model("Order", {});\nOrder.deleteMany({});\n'
        self.source("api", {"src/a.js": old})
        done = run(ddl.main, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        self.assertIn("none was read", done[2])
        self.assertEqual(self.nodes("table"), {})

    def test_the_rows_of_java_tables_stay_as_they_are(self) -> None:
        self.source("api", {"src/Order.java": ENTITY})
        self.draw()
        row = self.nodes("table")["table.code.api/모름/orders"]
        self.assertEqual((row["label"], row["summary"], row["attrs_json"]),
                         ("orders", "Table orders: 코드에 이름이 있고, 정의는 보지 못함", '{"database":"모름","schema":"모름"}'))


if __name__ == "__main__":
    unittest.main()
