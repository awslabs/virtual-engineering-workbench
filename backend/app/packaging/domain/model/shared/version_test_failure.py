"""Why a recipe or component version test failed, in a line its owner can act on."""

import json
import re
from typing import Optional

MAX_REASON_LENGTH = 500
TEST_COMMANDS_FAILED = "The setup or test commands did not succeed on the test instance."
ACCOUNT_ID_MASK = "<account-id>"
# Any user who can open the version sees the reason; ARNs keep their resource, which is what the owner acts on.
_ACCOUNT_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")


def failure_reason(error: Optional[dict]) -> Optional[str]:
    """Builds the reason from the error a testing state machine caught.

    Args:
        error: The Step Functions error object (`Error` and `Cause`), or None or empty when no task failed.

    Returns:
        `<Error>: <message>` with 12-digit AWS account IDs replaced by ACCOUNT_ID_MASK, cut to
        MAX_REASON_LENGTH, or None when there is no error. A Lambda fault's Cause is JSON with a stack
        trace; only its errorMessage is kept.
    """
    if not error or not error.get("Error"):
        return None
    message = _cause_message(error.get("Cause"))
    reason = f"{error['Error']}: {message}" if message else error["Error"]
    return _ACCOUNT_ID.sub(ACCOUNT_ID_MASK, reason)[:MAX_REASON_LENGTH]


def _cause_message(cause: Optional[str]) -> Optional[str]:
    if not cause:
        return None
    try:
        parsed = json.loads(cause)
    except ValueError:
        return cause.strip().splitlines()[0] if cause.strip() else None
    if isinstance(parsed, dict):
        return parsed.get("errorMessage")
    return None
