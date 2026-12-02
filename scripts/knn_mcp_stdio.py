#!/usr/bin/env python3
"""Compatibility entry point for the KNN stdio bridge."""

from knn_agent_bridge import stdio


if __name__ == "__main__":
    try:
        stdio()
    except KeyboardInterrupt:
        pass
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
