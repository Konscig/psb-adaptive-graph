"""Shared serialization gate for calls to the free remote LLM endpoint.

The demo model rejects bursts of parallel requests. Serializing remote calls
inside the process keeps cached card analyses stable and avoids spurious 429s
when a user opens several cards quickly.
"""

from threading import BoundedSemaphore

LLM_GATE = BoundedSemaphore(1)
