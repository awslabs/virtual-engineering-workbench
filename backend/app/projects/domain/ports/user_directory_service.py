import abc
from typing import Optional


class UserDirectoryService(abc.ABC):
    """Abstract port for looking up attributes of the identity provider's users.

    Decouples the domain from the concrete identity provider (Cognito today;
    another IdP later) so handlers can enrich domain entities — e.g. populate
    ``userEmail`` on a project assignment — without taking a dependency on
    a specific SDK.
    """

    @abc.abstractmethod
    def get_user_email(self, user_tid: str) -> Optional[str]:
        """Return the email of the user identified by ``user_tid``.

        ``user_tid`` is the user id VEW stores on assignments: the IdP's
        user-id claim (``custom:user_tid`` in Cognito) as the authorizer
        normalises it, the part before any ``@``, uppercased. The IdP keeps
        the claim as it issued it, so implementations compare the two in
        that normalised form.

        Returns ``None`` if the user is not found or if the lookup fails for
        any reason. Callers MUST treat ``None`` as "email unknown" rather
        than as a hard error: a missing email is recoverable (the UI will
        render a blank column) while an unavailable IdP should not block
        user onboarding.
        """
