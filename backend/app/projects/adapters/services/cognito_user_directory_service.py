import logging
from typing import TYPE_CHECKING, Optional

from app.projects.domain.ports import user_directory_service

if TYPE_CHECKING:
    from mypy_boto3_cognito_idp import CognitoIdentityProviderClient

_USER_TID_ATTRIBUTE = "custom:user_tid"
_EMAIL_ATTRIBUTE = "email"


def _vew_user_id(user_tid: str) -> str:
    """Return the user id VEW knows a ``custom:user_tid`` claim by.

    The same rule as the authorizer's ``JWTAuthorizer.__sanitize_user_name``,
    which makes the id stored on assignments: the part before any ``@``,
    uppercased. Cognito keeps the claim as the IdP issued it (an Entra ID
    object id is lowercase), so both sides are compared in this form.
    """
    return user_tid.split("@")[0].upper()


class CognitoUserDirectoryService(user_directory_service.UserDirectoryService):
    """Cognito-backed implementation of ``UserDirectoryService``.

    Looks up the ``email`` attribute for the Cognito user whose
    ``custom:user_tid`` is the supplied user id once both are normalised the
    way VEW makes user ids (see ``_vew_user_id``).

    Cognito does not support server-side filtering on custom attributes via
    ``ListUsers --filter``, so this adapter paginates through the pool and
    matches client-side. That is acceptable for VEW's user-pool scale
    (hundreds to low thousands); if a deployment outgrows it, cache this
    lookup or maintain a reverse index on the ``user_tid``.

    Any failure degrades gracefully to ``None``: a missing email must never
    block user onboarding.
    """

    _PAGE_SIZE = 60  # Cognito ListUsers hard cap

    def __init__(
        self,
        cognito_client: "CognitoIdentityProviderClient",
        user_pool_id: str,
        logger: logging.Logger,
    ):
        self._client = cognito_client
        self._user_pool_id = user_pool_id
        self._logger = logger

    def get_user_email(self, user_tid: str) -> Optional[str]:
        if not user_tid:
            return None

        wanted = _vew_user_id(user_tid)

        try:
            paginator = self._client.get_paginator("list_users")
            pages = paginator.paginate(
                UserPoolId=self._user_pool_id,
                AttributesToGet=[_USER_TID_ATTRIBUTE, _EMAIL_ATTRIBUTE],
                PaginationConfig={"PageSize": self._PAGE_SIZE},
            )

            for page in pages:
                for cognito_user in page.get("Users", []):
                    attributes = {attr["Name"]: attr.get("Value") for attr in cognito_user.get("Attributes", [])}

                    candidate = attributes.get(_USER_TID_ATTRIBUTE)
                    if candidate and _vew_user_id(candidate) == wanted:
                        return attributes.get(_EMAIL_ATTRIBUTE)

            self._logger.info(
                "No Cognito user found for user_tid=%s in pool=%s",
                user_tid,
                self._user_pool_id,
            )
            return None

        except Exception:
            # Lookup is best-effort — we don't want identity-provider issues
            # to block user onboarding. Log and return None so the caller
            # persists the assignment with userEmail=None, mirroring the
            # pre-existing behavior for assignments where the email simply
            # isn't known yet.
            self._logger.exception(
                "Failed to look up Cognito email for user_tid=%s in pool=%s",
                user_tid,
                self._user_pool_id,
            )
            return None
