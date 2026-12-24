"""The three tables of `cache.db` as Peewee sees them. The file lies on users' computers: they are made as they always were."""

from __future__ import annotations

import logging

import peewee as pw

logging.getLogger("peewee").setLevel(logging.CRITICAL)  # its debug lines quote the values of a statement


class CacheEntry(pw.Model):
    key = pw.TextField(primary_key=True, null=True)  # `TEXT PRIMARY KEY`, without a NOT NULL, in each of the three
    source = pw.TextField()
    kind = pw.TextField()
    anchor_json = pw.TextField()
    locator_path = pw.TextField()
    text = pw.TextField()
    byte_size = pw.IntegerField()
    last_read_seq = pw.IntegerField()

    class Meta:
        table_name = "cache_entry"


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
