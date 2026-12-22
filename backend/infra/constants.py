from aws_cdk import aws_lambda

from app.shared.api.bounded_contexts import BoundedContext

PRIVATE_API_ENDPOINT = False
LOCAL_BUNDLING = True

X86_ARCH_KEY = aws_lambda.Architecture.X86_64
ARM_ARCH_KEY = aws_lambda.Architecture.ARM_64

LAMBDA_ARCHITECTURE = ARM_ARCH_KEY

VEW_NAMESPACE = "VirtualEngineeringWorkbench"

ARTIFACTS_STORAGE_RESOURCE_NAME = "artifacts-storage"
AUDIT_LOGGING_KEY_ARN_SSM_PARAM_NAME = "/virtual-workbench/{environment}/audit-logging-secret-arn"
AUDIT_LOGGING_KEY_NAME_SSM_PARAM_NAME = "/virtual-workbench/{environment}/audit-logging-secret-name"
WAF_API_ACL_ARN_SSM_PARAM_NAME = "/virtual-workbench/{environment}/ui/waf-api-acl-arn"
COGNITO_USER_POOL_ID_SSM_PARAM_NAME = "/{organization_prefix}-{application_prefix}-ui-{environment}/user-pool-id"
COGNITO_USER_POOL_DOMAIN_SSM_PARAM_NAME = (
    "/{organization_prefix}-{application_prefix}-ui-{environment}/user-pool-domain"
)

CUSTOM_DNS_API_PATH_PACKAGING = "packaging"
CUSTOM_DNS_API_PATH_PROJECTS = "projects"
CUSTOM_DNS_API_PATH_PUBLISHING = "publishing"
CUSTOM_DNS_API_PATH_PROVISIONING = "provisioning"
CUSTOM_DNS_S2S_API_PATH_PROJECTS = "clients/projects"
CUSTOM_DNS_S2S_API_PATH_PROVISIONING = "clients/provisioning"
CUSTOM_DNS_S2S_API_PATH_PACKAGING = "clients/packaging/v1"
CUSTOM_DNS_IAM_API_PATH_PROVISIONING = "iam/provisioning"
CUSTOM_DNS_IAM_API_PATH_PROJECTS = "iam/projects"

COMPONENTS_DEFINITIONS_BUCKET = "components-defs"
COMPONENTS_VERSIONS_TESTS_BUCKET = "components-tests"
PRODUCT_PACKAGING_ADMIN_ROLE = "ProductPackagingAdminRole"
PRODUCT_PACKAGING_EVENTS_DETAIL_TYPE = "Image Builder SNS notification"
PRODUCT_PACKAGING_EVENTS_SOURCE = "Workbench Image Service"
PRODUCT_PACKAGING_INSTANCE_PROFILE = "ProductPackagingInstanceProfile"
PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP = "ProductPackagingInstanceSecurityGroup"
PRODUCT_PACKAGING_INSTANCE_ROLE = "ProductPackagingInstanceRole"
PRODUCT_PACKAGING_TARGET_EVENT_BUS_NAME = "tools-integration-events"
PRODUCT_PACKAGING_TOPIC = "ProductPackagingTopic"
RECIPES_DEFINITIONS_BUCKET = "recipes-defs"
RECIPES_VERSIONS_TESTS_BUCKET = "recipes-tests"
BUILD_LOGS_BUCKET = "build-logs"
PRODUCT_PUBLISHING_LAUNCH_CONSTRAINT_ROLE = "ProductPublishingLaunchConstraintRoleV2"
PRODUCT_PUBLISHING_ADMIN_ROLE = "ProductPublishingAdminRoleV2"
PRODUCT_PUBLISHING_CONFIGURATION_ROLE = "ProductPublishingConfigurationRole"
PRODUCT_PUBLISHING_IMAGE_SERVICE_ROLE = "ProductPublishingImageServiceRole"
PRODUCT_PUBLISHING_USE_CASE_ROLE = "ProductPublishingUseCaseRoleV2"

IMAGE_SHARING_KEY_NAME = "key-image"
PACKAGING_IMAGE_SERVICE_ROLE = "PackagingImageServiceRole"

PROJECTS_ACCOUNT_BOOTSTRAP_ROLE = "VEWAccountBootstrapRole"
PROJECTS_DYNAMIC_BOOTSTRAP_ROLE = "VEWDynamicBootstrapRole"
PROJECTS_TOOLKIT_STACK_NAME = "VEWCDKToolkit"
PROJECTS_TOOLKIT_STACK_QUALIFIER = "ioc760get"
PROJECTS_SPOKE_ACCOUNT_SECRETS_SCOPE = "spoke-cfg"
PROJECTS_SPOKE_ACCOUNT_SSM_PARAMETER_SCOPE = "spoke-cfg"

PROVISIONED_PRODUCT_INSTANCE_PROFILE_POLICY = "ProvisionedProductInstanceProfilePermissionsPolicyV2"
PROVISIONED_PRODUCT_TASK_ROLE_POLICY = "ProvisionedProductTaskRolePermissionsPolicyV2"

CATALOG_SERVICE_EVENTS_DETAIL_TYPE = "Catalog SNS notifications"
CATALOG_SERVICE_EVENTS_SOURCE = "Workbench Catalog Service"

LAMBDA_ALIAS_NAME = "live_v2"

RESOURCE_ACCESS_MANAGEMENT_TAG_NAME = "vew:shared-with-spoke"

PRODUCT_PROVISIONING_ROLE = "WorkbenchWebAppProvisioningRoleV2"
# AWS::EC2::KeyPair stores the private key at /ec2/keypair/<key-pair-id>. Workbench templates
# output that path as the SSH key path, and the provisioning role reads it for the key download.
EC2_KEY_PAIR_SSM_PARAMETER_PREFIX = "/ec2/keypair"


AUTH_BC_NAME = "authorization"
AUTH_BC_POLICY_STORE_SSM_PARAM = "avp-config/{bc_name}"
AUTH_BC_HANDLER_PARAM_NAME = "authorizer-arn"
AUTH_BC_HANDLER_ROLE_PARAM_NAME = "authorizer-role-arn"
AUTH_BC_HANDLER_ROLE_ARN_EXPORT_NAME = f"{AUTH_BC_NAME}-authorizer-request-events-handler-role-arn"
AUTH_BC_SCHEDULED_JOB_HANDLER_ROLE_ARN_EXPORT_NAME = f"{AUTH_BC_NAME}-scheduled-jobs-handler-role-arn"
CEDAR_POLICY_NAMESPACE = "VEW"

# --- vew CLI API router ---
# Path-routing layer giving the vew CLI a single endpoint in front of the per
# bounded-context API Gateways. Only deployed when there is no custom API domain;
# with one configured, ApiIntegrationStack already provides the unified host.
VEW_API_ROUTER_COMPONENT_NAME = "vew-api-router"

# Taken from BoundedContext rather than spelled out, so a rename cannot silently
# stop routing a context. Deliberately a subset: AUTHORIZATION has no user-facing
# API the CLI calls — it backs the Cedar authorizer the other contexts invoke — so
# routing it would expose an endpoint with no caller.
#
# Each entry needs an SSM parameter at /<prefix>-<bc>-api-<env>/api/url, which the
# context's own stack publishes. Adding a context here without that parameter
# fails the router's deploy.
VEW_API_ROUTER_BOUNDED_CONTEXTS: list[str] = [
    BoundedContext.PROJECTS.value,
    BoundedContext.PACKAGING.value,
    BoundedContext.PUBLISHING.value,
    BoundedContext.PROVISIONING.value,
]

# MCP Gateway (AgentCore-based)
# One Amazon Bedrock AgentCore Gateway aggregates the opted-in bounded-context
# REST APIs behind a single MCP endpoint. Callers obtain a Cognito access token
# from the gateway's app client (auth-code + PKCE, no secret) and drive the
# gateway from any MCP client. The client itself is created by the frontend
# stack from its AdditionalAppClients config; register these URIs there.
MCP_GATEWAY_OAUTH_CALLBACK_PORT = 19876
# Cognito requires exact callback matches, so register a small port range, with
# and without a /callback path. localhost only: Cognito, and the frontend's
# AdditionalAppClients validation, accept plain http for localhost and no other
# host, so a 127.0.0.1 entry fails the frontend deploy. The Claude and Kiro
# configs this stack prints both use localhost.
MCP_GATEWAY_OAUTH_REDIRECT_URIS = [
    f"http://localhost:{port}{path}"
    for port in range(MCP_GATEWAY_OAUTH_CALLBACK_PORT, MCP_GATEWAY_OAUTH_CALLBACK_PORT + 5)
    for path in ("", "/callback")
]

MCP_AGENTCORE_COMPONENT_NAME = "mcp-gateway-agentcore"
MCP_AGENTCORE_SPEC_BUCKET_NAME = "mcp-specs"

# The Command document, in each workbench account, that lets an SSH public key log in to a workbench for five minutes.
# Provisioning names it in the session policy (app/provisioning/domain/model/session_credentials.py). The usecase stack
# keeps its own copy because the account onboarding image does not carry app/provisioning.
SSH_PUBLIC_KEY_DOCUMENT_NAME = "VEW-SshPublicKey"
