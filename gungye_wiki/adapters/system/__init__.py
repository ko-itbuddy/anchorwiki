"""The one place that asks which system this is: Windows, macOS or Linux.

What differs between them is asked for by what the caller needs, never by the name of a system. A rule about names, paths
or quoting takes `windows: bool | None = None`, None for this computer, so that one computer can check every answer.
tests/test_one_place_for_systems.py fails when another file asks.
"""
