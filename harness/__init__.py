"""RIFT Ground-Truth Benchmark Harness.

Contains ground-truth generation, sealed benchmark dataset execution,
and harness-side fault injectors (e.g. stress-ng, kubectl).
These modules must never be imported by RIFT runtime/executor packages.
"""
