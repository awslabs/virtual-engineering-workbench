import logging
from unittest import mock

import assertpy
import boto3
import moto
import pytest

from app.projects.adapters.services import cognito_user_directory_service

TEST_REGION = "us-east-1"


@pytest.fixture
def cognito_client():
    with moto.mock_aws():
        yield boto3.client("cognito-idp", region_name=TEST_REGION)


@pytest.fixture
def user_pool(cognito_client):
    pool = cognito_client.create_user_pool(
        PoolName="test-pool",
        Schema=[
            {
                "Name": "user_tid",
                "AttributeDataType": "String",
                "Mutable": True,
                "Required": False,
            },
            {
                "Name": "email",
                "AttributeDataType": "String",
                "Mutable": True,
                "Required": True,
            },
        ],
        UsernameAttributes=["email"],
    )
    return pool["UserPool"]


def _create_user(cognito_client, user_pool_id, email, user_tid):
    cognito_client.admin_create_user(
        UserPoolId=user_pool_id,
        Username=email,
        UserAttributes=[
            {"Name": "email", "Value": email},
            {"Name": "email_verified", "Value": "true"},
            {"Name": "custom:user_tid", "Value": user_tid},
        ],
        MessageAction="SUPPRESS",
    )


def test_returns_email_when_user_tid_matches(cognito_client, user_pool):
    # Arrange
    _create_user(cognito_client, user_pool["Id"], "alice@example.com", "ALICE")
    _create_user(cognito_client, user_pool["Id"], "bob@example.com", "BOB")

    service = cognito_user_directory_service.CognitoUserDirectoryService(
        cognito_client=cognito_client,
        user_pool_id=user_pool["Id"],
        logger=logging.getLogger("test"),
    )

    # Act & Assert
    assertpy.assert_that(service.get_user_email("ALICE")).is_equal_to("alice@example.com")
    assertpy.assert_that(service.get_user_email("BOB")).is_equal_to("bob@example.com")


def test_returns_none_when_user_tid_not_found(cognito_client, user_pool):
    # Arrange
    _create_user(cognito_client, user_pool["Id"], "alice@example.com", "ALICE")

    service = cognito_user_directory_service.CognitoUserDirectoryService(
        cognito_client=cognito_client,
        user_pool_id=user_pool["Id"],
        logger=logging.getLogger("test"),
    )

    # Act & Assert
    assertpy.assert_that(service.get_user_email("DOES_NOT_EXIST")).is_none()


def test_returns_none_for_empty_user_tid(cognito_client, user_pool):
    service = cognito_user_directory_service.CognitoUserDirectoryService(
        cognito_client=cognito_client,
        user_pool_id=user_pool["Id"],
        logger=logging.getLogger("test"),
    )

    assertpy.assert_that(service.get_user_email("")).is_none()


def test_matches_the_claim_as_the_idp_issued_it(cognito_client, user_pool):
    # Cognito keeps custom:user_tid as the IdP issued it, an Entra ID object
    # id in lowercase, while the id VEW stores on assignments is the
    # authorizer's uppercased form of it.
    object_id = "b744605d-3690-401d-9957-38b02ff8d269"
    _create_user(cognito_client, user_pool["Id"], "alice@example.com", object_id)

    service = cognito_user_directory_service.CognitoUserDirectoryService(
        cognito_client=cognito_client,
        user_pool_id=user_pool["Id"],
        logger=logging.getLogger("test"),
    )

    assertpy.assert_that(service.get_user_email(object_id.upper())).is_equal_to("alice@example.com")
    assertpy.assert_that(service.get_user_email(object_id)).is_equal_to("alice@example.com")


def test_matches_an_email_shaped_claim_by_its_local_part(cognito_client, user_pool):
    # The authorizer keeps only the part of the claim before "@", so VEW
    # knows a user whose claim is "carol@corp.example" as "CAROL".
    _create_user(cognito_client, user_pool["Id"], "carol@example.com", "carol@corp.example")

    service = cognito_user_directory_service.CognitoUserDirectoryService(
        cognito_client=cognito_client,
        user_pool_id=user_pool["Id"],
        logger=logging.getLogger("test"),
    )

    assertpy.assert_that(service.get_user_email("CAROL")).is_equal_to("carol@example.com")
    assertpy.assert_that(service.get_user_email("CAROLINE")).is_none()


def test_returns_none_and_logs_when_cognito_raises():
    # Simulate an unavailable IdP — the adapter must degrade gracefully so
    # user onboarding is not blocked by a transient Cognito outage.
    broken_client = mock.MagicMock()
    broken_client.get_paginator.side_effect = RuntimeError("cognito is down")
    logger = mock.MagicMock(spec=logging.Logger)

    service = cognito_user_directory_service.CognitoUserDirectoryService(
        cognito_client=broken_client,
        user_pool_id="us-east-1_fake",
        logger=logger,
    )

    assertpy.assert_that(service.get_user_email("ALICE")).is_none()
    logger.exception.assert_called_once()
