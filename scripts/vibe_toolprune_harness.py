#!/usr/bin/env python3
"""Run the local Vibe tool-capability matrix for issue #256.

    python3 scripts/vibe_toolprune_harness.py [--output FILE]

The provider and MCP fixtures are loopback-only and scripted. No hosted model is called.
--output writes the measured JSON summary to FILE, outside the repository by convention.
"""
import os
import runpy
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    argv = sys.argv[1:]
    env = dict(os.environ)
    if '--output' in argv:
        index = argv.index('--output')
        if index + 1 >= len(argv):
            raise SystemExit(__doc__)
        env['TE_VIBE_TOOLPRUNE_OUTPUT'] = argv[index + 1]
        del argv[index:index + 2]
    if argv:
        raise SystemExit(__doc__)
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        runpy.run_path(os.path.join(REPO, 'tests', 'drivers', 'vibe_toolprune_local.py'),
                       run_name='__main__')
    finally:
        os.environ.clear()
        os.environ.update(saved)


if __name__ == '__main__':
    main()
