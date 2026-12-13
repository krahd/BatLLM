"""Cross-platform launcher for BatLLM."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


from util.compat import require_supported_python  # noqa: E402

require_supported_python("BatLLM")

if __name__ == "__main__" and len(sys.argv) in (3, 4) and sys.argv[1] == "--packaging-window-test":
    from util.frozen_gui import check_window
    live_model = sys.argv[3] if len(sys.argv) == 4 else None
    raise SystemExit(check_window("game", int(sys.argv[2]), live_model=live_model))


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--packaging-startup-test":
    from util.frozen_gui import check_window
    raise SystemExit(check_window("game", int(sys.argv[2]), startup_state=sys.argv[3]))


if __name__ == "__main__" and sys.argv[1:] == ["--packaging-profile-test"]:
    from util.frozen_selftest import verify_frozen_upgrade_profile
    raise SystemExit(verify_frozen_upgrade_profile())


if __name__ == "__main__" and sys.argv[1:] == ["--packaging-self-test"]:
    from util.frozen_selftest import verify_frozen_bundle
    raise SystemExit(verify_frozen_bundle(check_helper=True))


from main import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
