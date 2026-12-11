import json

import assertpy
import pytest

from app.packaging.domain.model.shared import version_test_failure


@pytest.mark.parametrize("error", [None, {}, {"Cause": "no error name"}])
def test_failure_reason_is_none_without_an_error(error):
    assertpy.assert_that(version_test_failure.failure_reason(error)).is_none()


def test_failure_reason_keeps_a_lambda_message_and_drops_its_stack_trace():
    cause = json.dumps(
        {
            "errorMessage": "Subnet subnet-123 has no free IP addresses",
            "errorType": "DomainException",
            "stackTrace": ['  File "/var/task/handler.py", line 12, in handle\n'],
        }
    )

    reason = version_test_failure.failure_reason({"Error": "DomainException", "Cause": cause})

    assertpy.assert_that(reason).is_equal_to("DomainException: Subnet subnet-123 has no free IP addresses")


def test_failure_reason_takes_the_first_line_of_a_plain_cause():
    reason = version_test_failure.failure_reason({"Error": "States.Timeout", "Cause": "Task timed out\nafter 3600s"})

    assertpy.assert_that(reason).is_equal_to("States.Timeout: Task timed out")


def test_failure_reason_is_the_error_alone_without_a_cause():
    assertpy.assert_that(version_test_failure.failure_reason({"Error": "States.TaskFailed"})).is_equal_to(
        "States.TaskFailed"
    )


def test_failure_reason_is_cut_to_the_maximum_length():
    reason = version_test_failure.failure_reason({"Error": "E", "Cause": "x" * 2000})

    assertpy.assert_that(reason).is_length(version_test_failure.MAX_REASON_LENGTH)


def test_failure_reason_masks_the_account_id_in_an_arn():
    reason = version_test_failure.failure_reason(
        {
            "Error": "AccessDeniedException",
            "Cause": "User: arn:aws:sts::123456789012:assumed-role/vew-testing/session is not authorized",
        }
    )

    assertpy.assert_that(reason).is_equal_to(
        "AccessDeniedException: User: arn:aws:sts::<account-id>:assumed-role/vew-testing/session is not authorized"
    )


def test_failure_reason_masks_a_bare_account_id_and_leaves_other_numbers():
    reason = version_test_failure.failure_reason(
        {"Error": "States.TaskFailed", "Cause": "Account 123456789012 has no quota left for 1234567890123 vCPUs"}
    )

    assertpy.assert_that(reason).is_equal_to(
        "States.TaskFailed: Account <account-id> has no quota left for 1234567890123 vCPUs"
    )
