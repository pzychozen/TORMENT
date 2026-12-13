"""Subprocess probe for the same installed Windows ownership implementation."""
from pathlib import Path
import sys

def main():
    source = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(source))
    from torment_service.substrate import home_ownership
    assert Path(home_ownership.__file__).resolve().is_relative_to(source)
    try:
        lock = home_ownership.HomeLock(Path(sys.argv[2]), exclusive=True)
        lock.close()
    except home_ownership.HomeOwnershipBusy:
        return 23
    print('exclusive lease opened and released from ' + str(source))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
