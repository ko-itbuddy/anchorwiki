"""The three tables of `cache.db` as Peewee sees them. The file lies on users' computers: they are made as they always were."""

from __future__ import annotations

import peewee as pw


class CacheEntry(pw.Model):
    key = pw.TextField(primary_key=True, null=True)  # `TEXT PRIMARY KEY`, without a NOT NULL, in each of the three
    source = pw.TextField()
    kind = pw.TextField()
    locator_path = pw.TextField()
    text = pw.TextField()
    byte_size = pw.IntegerField()
    last_read_seq = pw.IntegerField()

    class Meta:
        table_name = "cache_entry"
        indexes = ((("last_read_seq", "key"), False),)


class CacheEntryAnchor(pw.Model):
    entry_key = pw.ForeignKeyField(CacheEntry, column_name="entry_key", on_delete="CASCADE", backref="+")
    field = pw.TextField()
    val_type = pw.TextField()
    val_text = pw.TextField(null=True)
    val_int = pw.IntegerField(null=True)
    val_real = pw.FloatField(null=True)

    class Meta:
        table_name = "cache_entry_anchor"
        primary_key = pw.CompositeKey("entry_key", "field")


class CacheMeta(pw.Model):
    key = pw.TextField(primary_key=True, null=True)
    value = pw.TextField()

    class Meta:
        table_name = "cache_meta"


class CacheStats(pw.Model):
    key = pw.TextField(primary_key=True, null=True)
    value = pw.IntegerField()

    class Meta:
        table_name = "cache_stats"
