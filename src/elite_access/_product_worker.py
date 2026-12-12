"""Standalone product-mode worker entrypoint (independent of research.py)."""
from __future__ import annotations

from pathlib import Path
import sys

from .runtime import run_product_worker
from .runtime_common import read_json


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print('Usage: python -m elite_access._product_worker <config.json>', file=sys.stderr)
        return 2
    config = read_json(Path(args[0]))
    if not isinstance(config, dict) or config.get('mode') != 'product':
        raise ValueError('제품 워커는 mode="product" 설정만 실행할 수 있습니다.')
    run_product_worker(config)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
