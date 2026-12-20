"""Convenience entrypoint: python run.py <command> ..."""

import sys
from ebook_workflow.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
