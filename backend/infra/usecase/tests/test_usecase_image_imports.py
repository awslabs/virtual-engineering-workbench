import ast
import pathlib

from app.provisioning.domain.model import session_credentials
from infra import constants

BACKEND = pathlib.Path(__file__).parents[3]
# The app packages the account onboarding image carries (include in infra/backend/projects_app_stack.py).
IMAGE_APP_PACKAGES = ("app.projects", "app.shared", "app.usecase")


def _app_imports(path: pathlib.Path) -> list[str]:
    modules = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
    return [m for m in modules if m == "app" or m.startswith("app.")]


def test_usecase_app_imports_only_what_the_onboarding_image_carries():
    sources = [BACKEND / "usecase_app.py", *(BACKEND / "infra" / "usecase").rglob("*.py")]
    outside = {
        f"{path.relative_to(BACKEND)}: {module}"
        for path in sources
        if "tests" not in path.parts
        for module in _app_imports(path)
        if not module.startswith(IMAGE_APP_PACKAGES)
    }

    assert not outside, f"the account onboarding image cannot import these: {sorted(outside)}"


def test_ssh_public_key_document_name_matches_the_session_policy():
    assert constants.SSH_PUBLIC_KEY_DOCUMENT_NAME == session_credentials.SSH_PUBLIC_KEY_DOCUMENT
