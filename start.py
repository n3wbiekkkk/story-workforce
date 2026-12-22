"""Run the bundled skill locally. No registration or package installer required."""
import os
import sys
from pathlib import Path


if __name__ == '__main__':
    if sys.version_info < (3, 9):
        sys.exit('Please use Python 3.9 or newer.')
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root / 'skills' / 'story-workforce' / 'scripts'))
    from flow import cli
    if len(sys.argv) == 1:
        sys.argv.append('doctor')
    if not os.environ.get('STORY_WORKFORCE_ROOT') and not any(
        item == '--root' or item.startswith('--root=') for item in sys.argv[1:]
    ):
        sys.argv[1:1] = ['--root', str(root / 'Studio')]
    cli()
