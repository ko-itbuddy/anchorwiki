"""Tables used by Python code: invented code, with traps that must not link."""

from __future__ import annotations

import importlib.util
import textwrap
import unittest

import tests  # noqa: F401 - settings of its own

HAS_PARSERS = importlib.util.find_spec("sqlglot") is not None
needs_parsers = unittest.skipUnless(HAS_PARSERS, "needs the ddl extra (uv run --extra ddl)")


def use(files: dict[str, str]):
    from gungye_wiki.adapters.table_access.python import PythonTableReader

    return PythonTableReader().read({k: textwrap.dedent(v) for k, v in files.items()})


class Base(unittest.TestCase):
    def links(self, files: dict[str, str], at: str | None = None) -> set[str]:
        """`reads orders` of one function (or of all)."""
        found = use(files)
        self.gaps = [u.raw for u in found.unsure if at is None or u.spot.qualname == at]
        self.found = found
        return {f"{a.rel} {f'{a.table.schema}.' if a.table.schema else ''}{a.table.name}{'' if a.base == 'db:default' else ' ' + a.base}"
                for a in found.accesses if at is None or a.spot.qualname == at}


@needs_parsers
class TestSqlText(Base):
    def test_calls_that_run_sql(self) -> None:
        links = self.links({"a.py": '''
            import psycopg2
            Q = "SELECT * FROM orders"
            class Repo:
                def all(self, cur):
                    cur.execute(Q + " WHERE id = %s", (1,))
                    return cur.fetchall()
                def put(self, cur, x):
                    cur.executemany(f"INSERT INTO items (a) VALUES ({x})", [])
                    return cur.execute("UPDATE stock SET n = %(n)s WHERE id = %(id)s RETURNING id", {}).fetchone()
        '''})
        self.assertEqual(links, {"reads orders", "creates items", "updates stock"})
        self.assertEqual(self.gaps, [])
        self.assertEqual({a.spot.qualname for a in self.found.accesses}, {"Repo.all", "Repo.put"})

    def test_what_is_not_certain_is_a_gap(self) -> None:
        links = self.links({"a.py": '''
            """SELECT * FROM documented"""
            import sqlite3
            def f(cur, table, sql, command):
                cur.execute(f"SELECT * FROM {table} WHERE a = 1")
                cur.execute(sql)
                command.execute("start the job")
                note = "SELECT * FROM never_run"
        '''})
        self.assertEqual(links, set())
        self.assertEqual(sorted(self.gaps), ["SQL from a variable", "SQL text that no known call runs", "table name from a variable"])

    def test_modules_that_import_everything_from_each_other(self) -> None:
        ring = {f"p/m{i}.py": "import sqlite3\n" + "".join(f"from .m{j} import *\n" for j in range(8) if j != i) for i in range(8)}
        ring["p/m0.py"] += "Q = 'SELECT * FROM t'\n"
        ring["p/m7.py"] += "def f(c):\n    c.execute(Q)\n    c.execute(nowhere)\n"
        self.assertEqual(self.links(ring, "f"), {"reads t"})  # and ends: following every path would take 8! steps

    def test_two_libraries_are_two_connections(self) -> None:
        links = self.links({
            "a.py": "import sqlite3\ndef f(c): c.execute('SELECT * FROM cache')\n",
            "b.py": "import pymysql\ndef g(c): c.execute('SELECT * FROM orders')\n",
            "c.py": "def h(c): c.execute('SELECT * FROM other')\n"})
        self.assertEqual(links, {"reads cache db:sqlite", "reads orders db:mysql"})
        self.assertEqual(self.gaps, ["the source uses more than one database library"])


SA_MODELS = '''
    from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
    class Base(DeclarativeBase): pass
    links = Table("order_tag", Base.metadata, Column("a", Integer))
    class Order(Base):
        __tablename__ = "orders"
        id: Mapped[int] = mapped_column(primary_key=True)
        items: Mapped[list["Item"]] = relationship(back_populates="order")
        tags = relationship("Tag", secondary=links)
    class Item(Base):
        __tablename__ = "order_items"
        __table_args__ = {"schema": "sales"}
    class Tag(Base):
        __tablename__ = "tags"
    class Nameless(Base):
        id = Column(Integer)
    class Order2:
        __tablename__ = "not_a_model"
'''


@needs_parsers
class TestSqlAlchemy(Base):
    def test_text_from_a_variable_may_read_or_write(self) -> None:
        self.links({"a.py": "import sqlite3\n\ndef f(db: sqlite3.Connection, sql):\n    db.execute(sql)\n"}, "f")
        self.assertEqual([u.rel for u in self.found.unsure], ["reads or writes"])

    def both(self, code: str) -> set[str]:
        return self.links({"app/models.py": SA_MODELS, "app/repo.py": code}, "f")

    def test_statements(self) -> None:
        for code, expected in (
            ("select(Order).where(Order.id == 1)", {"reads orders"}),
            ("select(Order.id, Item).join(Item)", {"reads orders", "reads sales.order_items"}),
            ("select(Order).join(Order.tags)", {"reads orders", "reads tags", "reads order_tag"}),
            ("insert(Tag).values(a=1)", {"creates tags"}),
            ("update(Order).where(Order.id.in_(select(Item.id)))", {"updates orders", "reads sales.order_items"}),
            ("delete(links)", {"deletes order_tag"}),
            ("links.insert().values(a=1)", {"creates order_tag"}),
        ):
            with self.subTest(code):
                self.assertEqual(self.both(f'''
                    from sqlalchemy import select, insert, update, delete
                    from .models import Order, Item, Tag, links
                    def f(session): session.execute({code})
                '''), expected)
                self.assertEqual(self.gaps, [])

    def test_sessions(self) -> None:
        self.assertEqual(self.both('''
            from sqlalchemy.orm import Session
            from app.models import Order, Tag
            def f(db: Session):
                db.query(Order).filter(Order.id == 1).delete()
                db.get(Tag, 1)
                order = Order(id=1)
                db.add(order)
        '''), {"writes orders", "deletes orders", "reads tags"})
        self.assertEqual(self.gaps, [])

    def test_traps(self) -> None:
        self.assertEqual(self.both('''
            from sqlalchemy import select
            from sqlalchemy.orm import Session
            from app.models import Order, Order2, Nameless
            def f(db: Session, seen, thing, Kind):
                seen.add(thing)
                seen.add(Order(id=2))
                db.add(thing)
                select(Kind)
                select(Nameless)
                select(Order2)
                order = db.get(Order2, 1)
        '''), set())
        self.assertEqual(sorted(self.gaps), [
            "Nameless has no __tablename__", "Order given to add()", "add() of an object from a variable",
            "get of a model from a variable", "select of a model from a variable", "select of a model from a variable"])

    def test_a_changed_object_is_a_gap(self) -> None:
        self.assertEqual(self.both('''
            from sqlalchemy.orm import Session
            from app.models import Order
            def f(db: Session):
                order = db.get(Order, 1)
                order.state = 2
                db.commit()
        '''), {"reads orders"})
        self.assertEqual(self.gaps, ["Order: a changed object, stored when its session commits"])

    def test_flask_default_name_and_two_engines(self) -> None:
        flask = '''
            from flask_sqlalchemy import SQLAlchemy
            db = SQLAlchemy()
            class OrderLine(db.Model):
                id = db.Column(db.Integer, primary_key=True)
            def f(): return OrderLine.query.filter_by(id=1).first()
        '''
        self.assertEqual(self.links({"m.py": flask}, "f"), {"reads order_line"})
        self.assertEqual(self.found.accesses[0].named.by_default, "OrderLine")
        two = "from sqlalchemy import create_engine\nA = create_engine('a://')\nB = create_engine('b://')\n"
        self.assertEqual(self.links({"m.py": flask, "e.py": two}, "f"), set())
        self.assertEqual(self.gaps, ["more than one engine is made"])


DJANGO = '''
    from django.db import models
    class Stamped(models.Model):
        class Meta:
            abstract = True
    class Author(Stamped):
        name = models.TextField()
    class Tag(models.Model):
        class Meta:
            db_table = "labels"
    class Book(models.Model):
        author = models.ForeignKey(Author, on_delete=models.CASCADE, related_name="books")
        tags = models.ManyToManyField("Tag")
        title = models.TextField()
        def rename(self):
            self.save()
    class Novel(Book):
        pass
    class Shown(Book):
        class Meta:
            proxy = True
    class Special(models.Manager):
        def hot(self): return self.filter()
    class Shelf(models.Model):
        objects = Special()
'''


@needs_parsers
class TestDjango(Base):
    def app(self, code: str, **more: str) -> set[str]:
        body = "from django.shortcuts import get_object_or_404\nfrom django.db.models import Q, Count\nfrom .models import *\n" \
               "def f(request, x, kw):\n    " + code
        return self.links({"site/shop/models.py": DJANGO, "site/shop/views.py": body, **{k.replace("__", "/") + ".py": v for k, v in more.items()}}, "f")

    def test_uses(self) -> None:
        for code, expected in (
            ("Author.objects.all()", {"reads shop_author"}),
            ("Tag.objects.create(a=1)", {"creates labels"}),
            ("Book.objects.filter(title__icontains='a', author=x, author_id=2, author__id=3)", {"reads shop_book"}),
            ("Book.objects.filter(author__name='a').update(title='b')", {"updates shop_book", "reads shop_author"}),
            ("Book.objects.filter(Q(tags__a=1))", {"reads shop_book", "reads labels", "reads shop_book_tags"}),
            ("Author.objects.select_related().prefetch_related('books__tags')",
             {"reads shop_author", "reads shop_book", "reads labels", "reads shop_book_tags"}),
            ("qs = Book.objects.filter(title='a')\n    qs.delete()", {"reads shop_book", "deletes shop_book"}),
            ("b = get_object_or_404(Tag, pk=1)\n    b.save()", {"reads labels", "writes labels"}),
            ("Novel.objects.get(pk=1)", {"reads shop_novel", "reads shop_book"}),
            ("Shown.objects.get(pk=1)", {"reads shop_book"}),
            ("Author.objects.using('old').count()", {"reads shop_author db:old"}),
        ):
            with self.subTest(code):
                self.assertEqual(self.app(code), expected)
                self.assertEqual(self.gaps, [])

    def test_traps(self) -> None:
        for code, expected, gap in (
            ("Shelf.objects.hot()", set(), "Shelf.objects.hot"),
            ("Author.objects.filter(**kw)", {"reads shop_author"}, "Author: filter with names from a variable"),
            ("Author.objects.filter(nothing__name=1)", {"reads shop_author"}, "Author: nothing"),
            ("Author.objects.using(x).all()", set(), "Author on a connection from a variable"),
            ("x.save()", set(), "x.save()"),
        ):
            with self.subTest(code):
                self.assertEqual(self.app(code), expected)
                self.assertEqual(self.gaps, [gap])

    def test_self_and_labels(self) -> None:
        files = {"site/shop/models.py": DJANGO}
        self.assertEqual(self.links(files, "Book.rename"), {"writes shop_book"})
        config = "from django.apps import AppConfig\nclass C(AppConfig):\n    name = 'site.shop'\n    label = 'store'\n"
        self.assertEqual(self.app("Author.objects.all()", site__shop__apps=config), {"reads store_author"})
        router = "DATABASE_ROUTERS = ['site.Router']\n"
        self.assertEqual(self.app("Author.objects.all()", site__settings=router), set())
        self.assertEqual(self.gaps, ["a database router chooses the connection"])

    def test_raw_sql_on_a_named_connection(self) -> None:
        code = "with connections['old'].cursor() as c:\n        c.execute('SELECT * FROM t')"
        body = f"from django.db import connection, connections\ndef f():\n    {code}\n    connection.cursor().execute('DELETE FROM u')\n"
        self.assertEqual(self.links({"a.py": body}), {"reads t db:old", "deletes u"})

    def test_a_class_that_only_looks_like_a_model(self) -> None:
        self.assertEqual(self.links({"a.py": "import django\nclass Model: pass\nclass A(Model): objects = 1\ndef f(): A.objects.all()\n"}), set())


if __name__ == "__main__":
    unittest.main()
