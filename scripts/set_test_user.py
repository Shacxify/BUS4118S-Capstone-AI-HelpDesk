"""Put the test-set account (test.user@company.com) into a state before a test case.

    python scripts/set_test_user.py locked          # active | locked | disabled | no_mfa_backup
    python scripts/set_test_user.py --reset         # back to the seed data (clears tickets, outbox, audit log)

Mock MFA code: 482913 is valid; anything else (e.g. 000000) is not. Two wrong codes escalate.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.workflow import mock_systems  # noqa: E402
from app.workflow.mock_systems import TEST_USER, TEST_USER_STATES, MockDirectory  # noqa: E402

if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--reset":
        mock_systems.reset()
        print("Mock data reset to the seed files.")
    elif arg in TEST_USER_STATES:
        user = MockDirectory().set_test_user_state(arg)
        print(f"{TEST_USER} is now '{arg}': status={user['status']}, locked={user['locked']}, mfa={user['mfa_method']}")
    else:
        print(__doc__)
        sys.exit(1)
