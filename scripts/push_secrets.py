"""Copy .secrets to AWS Parameter Store. Calendar ids already there are kept."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from social_calendar.store import LocalStore, SsmStore  # noqa: E402

local, remote = LocalStore(), SsmStore(sys.argv[1])
if not local.read("google"):
    sys.exit("Run scripts/authorize.py first.")
for name in ("google", "keys"):
    if value := local.read(name):
        remote.write(name, value, secret=True)
        print(f"Saved {name}")
if (calendars := local.read("calendars")) and not remote.read("calendars"):
    remote.write("calendars", calendars)
    print("Saved calendars")
