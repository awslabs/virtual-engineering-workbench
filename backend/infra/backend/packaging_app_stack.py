import enum
import json
from typing import Optional

import aws_cdk
import cdk_nag
import constructs
from aws_cdk import (
    aws_apigateway,
    aws_dynamodb,
    aws_ec2,
    aws_events,
    aws_events_targets,
    aws_iam,
    aws_pipes_alpha,
    aws_scheduler,
    aws_ssm,
)

from app.packaging import domain
from app.shared.api import bounded_contexts
from infra import config, constants
from infra.auth import packaging_auth, packaging_auth_schema
from infra.backend import vew_bounded_context_stack
from infra.constructs import (
    backend_app_api_auth,
    backend_app_entrypoints,
    backend_app_event_bus,
    backend_app_openapi,
    backend_app_openapi_oauth,
    backend_app_storage,
    shared_layer,
)
from infra.constructs.component_version_testing import component_version_testing_state_machine
from infra.constructs.pipes import topic_to_event_bus_pipe
from infra.constructs.recipe_version_testing import recipe_version_testing_state_machine
from infra.constructs.sns import topic
from infra.helpers import ops_monitoring

# Global variables
GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN = "gsi_custom_query_by_build_version_arn"
GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION = "gsi_custom_query_by_recipe_id_and_version"
GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY = "gsi_custom_query_by_status_key"
GSI_NAME_ENTITIES = "gsi_entities"
GSI_NAME_INVERTED_PK = "gsi_inverted_primary_key"
GSI_NAME_IMAGE_UPSTREAM_ID = "gsi_image_upstream_id"
IMAGE_KEY_NAME = constants.IMAGE_SHARING_KEY_NAME
PACKAGING_MARKETPLACE_LICENSE_MANAGER_ACTIONS = [
    "license-manager:ListReceivedLicenses",
]
PRODUCT_PACKAGING_ADMIN_ROLE = constants.PRODUCT_PACKAGING_ADMIN_ROLE
PRODUCT_PACKAGING_INSTANCE_PROFILE_NAME = constants.PRODUCT_PACKAGING_INSTANCE_PROFILE
PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP_NAME = constants.PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP
PRODUCT_PACKAGING_TOPIC_NAME = constants.PRODUCT_PACKAGING_TOPIC
SYSTEM_CONFIGURATION_MAPPING = {
    "Linux": {
        "amd64": {
            "Ubuntu 24": {
                "ami_ssm_param_name": "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id",
                "command_ssm_document_name": "AWS-RunShellScript",
                "instance_type": "m7i.2xlarge",
                "run_testing_command": "awstoe run --documents << documents >> --execution-id /<< instance_id >> --log-s3-bucket-name << log_s3_bucket_name >> --log-s3-key-prefix << object_id >>/<< version_id >> --trace",
                "setup_testing_environment_command": "curl https://awstoe-us-east-1.s3.us-east-1.amazonaws.com/latest/linux/amd64/awstoe --output /usr/bin/awstoe && chmod +x /usr/bin/awstoe",
            },
        },
        "arm64": {
            "Ubuntu 24": {
                "ami_ssm_param_name": "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id",
                "command_ssm_document_name": "AWS-RunShellScript",
                "instance_type": "m8g.2xlarge",
                "run_testing_command": "awstoe run --documents << documents >> --execution-id /<< instance_id >> --log-s3-bucket-name << log_s3_bucket_name >> --log-s3-key-prefix << object_id >>/<< version_id >> --trace",
                "setup_testing_environment_command": "curl https://awstoe-us-east-1.s3.us-east-1.amazonaws.com/latest/linux/arm64/awstoe --output /usr/bin/awstoe && chmod +x /usr/bin/awstoe",
            },
        },
    },
    "Windows": {
        "amd64": {
            "Microsoft Windows Server 2025": {
                "ami_ssm_param_name": "/aws/service/ami-windows-latest/Windows_Server-2025-English-Core-Base",
                "command_ssm_document_name": "AWS-RunPowerShellScript",
                "instance_type": "m7i.2xlarge",
                "run_testing_command": "awstoe run --documents << documents >> --execution-id /<< instance_id >> --log-s3-bucket-name << log_s3_bucket_name >> --log-s3-key-prefix << object_id >>/<< version_id >> --trace; exit $LastExitCode",
                "setup_testing_environment_command": "Invoke-WebRequest https://awstoe-us-east-1.s3.us-east-1.amazonaws.com/latest/windows/amd64/awstoe.exe -OutFile C:\\Windows\\system32\\awstoe.exe ; exit $LastExitCode",
            },
        },
    },
}
PIPELINES_CONFIGURATION_MAPPING = {
    "Pipelines": {
        "amd64": {
            "allowed_build_instance_types": [
                "m7i.2xlarge",
                "m8a.2xlarge",
                "m8i.2xlarge",
                "m7i.4xlarge",
                "m8a.4xlarge",
                "m8i.4xlarge",
            ]
        },
        "arm64": {"allowed_build_instance_types": ["m8g.2xlarge", "m8g.4xlarge"]},
    }
}
VEW_SERVICE = "Packaging"


class Entrypoint(enum.StrEnum):
    API = "api"
    COMPONENT_VERSION_TESTING = "component-version-testing"
    RECIPE_VERSION_TESTING = "recipe-version-testing"
    DOMAIN_EVENTS = "domain-events"
    IMAGE_BUILDER_EVENTS = "image-builder-events"
    MARKETPLACE_AGREEMENT_EVENTS = "marketplace-agreement-events"
    S2S_API = "s2s-api"


class PackagingAppStack(vew_bounded_context_stack.VEWBoundedContextStack):
    def __init__(
        self,
        scope: constructs.Construct,
        id: str,
        app_config: config.AppConfig,
        custom_api_domain: Optional[str],
        product_packaging_topic: topic.Topic,
        resource_tags: dict[str, str] | None = None,
        provision_private_endpoint: bool = False,
        vpc_endpoint: Optional[aws_ec2.IVpcEndpoint] = None,
        **kwargs,
    ) -> None:
        super().__init__(scope, id, app_config=app_config, **kwargs)

        self._resource_tags = json.dumps(resource_tags or {})

        self._tools_account_id = None
        self._image_service_account_id = None

        self.configure_event_buses(app_config, product_packaging_topic)

        audit_logging_key_arn = aws_ssm.StringParameter.from_string_parameter_name(
            self,
            "SharedSharedAuditLogKeyARN",
            constants.AUDIT_LOGGING_KEY_ARN_SSM_PARAM_NAME.format(environment=app_config.environment),
        ).string_value

        audit_logging_key_name = aws_ssm.StringParameter.from_string_parameter_name(
            self,
            "SharedSharedAuditLogKeyName",
            constants.AUDIT_LOGGING_KEY_NAME_SSM_PARAM_NAME.format(environment=app_config.environment),
        ).string_value

        system_configuration_mapping = aws_ssm.StringParameter(
            self,
            "SystemConfigurationMapping",
            description="System Configuration Mapping.",
            parameter_name=f"/{app_config.format_resource_name('shared')}/system-configuration-mapping",
            string_value=json.dumps(SYSTEM_CONFIGURATION_MAPPING),
            tier=aws_ssm.ParameterTier.ADVANCED,
        )
        pipelines_configuration_mapping = aws_ssm.StringParameter(
            self,
            "PipelinesConfigurationMapping",
            description="Pipelines Configuration Mapping.",
            parameter_name=f"/{app_config.format_resource_name('shared')}/pipelines-configuration-mapping",
            string_value=json.dumps(PIPELINES_CONFIGURATION_MAPPING),
            tier=aws_ssm.ParameterTier.ADVANCED,
        )

        ami_factory_subnet_names = ",".join(list(app_config.component_specific.get("ami-factory-subnet-names")))

        # EventBridge scheduler group
        self._scheduler_group = aws_scheduler.CfnScheduleGroup(
            self,
            "SchedulerGroup",
            name=f"{app_config.bounded_context_name}",
        )

        # DynamoDB
        self._storage = backend_app_storage.BackendAppStorage(self, "PackagingAppStorage", app_config)

        self._storage.table.add_global_secondary_index(
            index_name=GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN,
            partition_key=aws_dynamodb.Attribute(name="QPK_ARN", type=aws_dynamodb.AttributeType.STRING),
        )
        self._storage.table.add_global_secondary_index(
            index_name=GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION,
            partition_key=aws_dynamodb.Attribute(name="QPK_RECIPE", type=aws_dynamodb.AttributeType.STRING),
            sort_key=aws_dynamodb.Attribute(name="QSK_VERSION", type=aws_dynamodb.AttributeType.STRING),
        )
        self._storage.table.add_global_secondary_index(
            index_name=GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY,
            partition_key=aws_dynamodb.Attribute(name="GSI_PK", type=aws_dynamodb.AttributeType.STRING),
            sort_key=aws_dynamodb.Attribute(name="GSI_SK", type=aws_dynamodb.AttributeType.STRING),
        )
        self._storage.table.add_global_secondary_index(
            index_name=GSI_NAME_ENTITIES,
            partition_key=aws_dynamodb.Attribute(name="entity", type=aws_dynamodb.AttributeType.STRING),
            sort_key=aws_dynamodb.Attribute(name="SK", type=aws_dynamodb.AttributeType.STRING),
        )
        self._storage.table.add_global_secondary_index(
            index_name=GSI_NAME_INVERTED_PK,
            partition_key=aws_dynamodb.Attribute(name="SK", type=aws_dynamodb.AttributeType.STRING),
            sort_key=aws_dynamodb.Attribute(name="PK", type=aws_dynamodb.AttributeType.STRING),
        )
        self._storage.table.add_global_secondary_index(
            index_name=GSI_NAME_IMAGE_UPSTREAM_ID,
            partition_key=aws_dynamodb.Attribute(name="imageUpstreamId", type=aws_dynamodb.AttributeType.STRING),
        )

        # Lambda functions
        self._packaging_app_layer = shared_layer.SharedLayer(
            self,
            "PackagingAppLayer",
            layer_version_name="packaging_app_libraries",
            entry="app/packaging/libraries",
        )

        self._shared_app_layer = shared_layer.SharedLayer(
            self,
            "SharedAppLayer",
            layer_version_name="shared_app_libraries",
            entry="app/shared",
        )

        domain_event_handler_name = app_config.format_resource_name(Entrypoint.DOMAIN_EVENTS)
        image_builder_event_handler_name = app_config.format_resource_name(Entrypoint.IMAGE_BUILDER_EVENTS)
        marketplace_agreement_event_handler_name = app_config.format_resource_name(
            Entrypoint.MARKETPLACE_AGREEMENT_EVENTS
        )
        component_version_testing_handler_name = app_config.format_resource_name(Entrypoint.COMPONENT_VERSION_TESTING)
        recipe_version_testing_handler_name = app_config.format_resource_name(Entrypoint.RECIPE_VERSION_TESTING)
        s2s_api_handler_name = app_config.format_resource_name(Entrypoint.S2S_API)

        self._backend_app = backend_app_entrypoints.BackendAppEntrypoints(
            self,
            "PackagingApp",
            app_config=app_config,
            global_env_vars={
                "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
            },
            app_entry_points=[
                backend_app_entrypoints.AppEntryPoint(
                    name=app_config.format_resource_name(Entrypoint.API),
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/api",
                    environment={
                        "RESOURCE_TAGS": self._resource_tags,
                        "ADMIN_ROLE": PRODUCT_PACKAGING_ADMIN_ROLE,
                        "AMI_FACTORY_AWS_ACCOUNT_ID": self.get_image_service_account_id(app_config),
                        "AMI_FACTORY_VPC_NAME": app_config.component_specific.get("ami-factory-vpc-name"),
                        "AMI_FACTORY_SUBNET_NAMES": ami_factory_subnet_names,
                        "AUDIT_LOGGING_KEY_NAME": audit_logging_key_name,
                        "API_BASE_PATH": constants.CUSTOM_DNS_API_PATH_PACKAGING,
                        "STRIP_PREFIXES": constants.CUSTOM_DNS_API_PATH_PACKAGING,
                        "COMPONENT_S3_BUCKET_NAME": app_config.component_specific["component-s3-bucket-name"].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                        "CUSTOM_DNS": custom_api_domain,
                        "DOMAIN_EVENT_BUS_ARN": self._event_bus.event_bus_arn,
                        "GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN": GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN,
                        "GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION": GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION,
                        "GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY": GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY,
                        "GSI_NAME_ENTITIES": GSI_NAME_ENTITIES,
                        "GSI_NAME_INVERTED_PK": GSI_NAME_INVERTED_PK,
                        "GSI_NAME_IMAGE_UPSTREAM_ID": GSI_NAME_IMAGE_UPSTREAM_ID,
                        "IMAGE_KEY_NAME": "-".join(
                            [
                                app_config.get_organization_prefix(),
                                app_config.get_application_prefix(),
                                IMAGE_KEY_NAME,
                            ]
                        ),
                        "INSTANCE_PROFILE_NAME": PRODUCT_PACKAGING_INSTANCE_PROFILE_NAME,
                        "INSTANCE_SECURITY_GROUP_NAME": PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP_NAME,
                        "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
                        "SYSTEM_CONFIGURATION_MAPPING_PARAM_NAME": system_configuration_mapping.parameter_name,
                        "PIPELINES_CONFIGURATION_MAPPING_PARAM_NAME": pipelines_configuration_mapping.parameter_name,
                        "TABLE_NAME": self._storage.table.table_name,
                        "TOPIC_NAME": PRODUCT_PACKAGING_TOPIC_NAME,
                        "LAYER_VERSION": self._shared_app_layer.layer.layer_version_arn,
                    },
                    permissions=[
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "secretsmanager:GetSecretValue",
                                    "secretsmanager:DescribeSecret",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    audit_logging_key_arn,
                                ],
                            )
                        ),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "sts:AssumeRole",
                                    "sts:TagSession",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    f"arn:aws:iam::{self.get_image_service_account_id(app_config)}:role/{PRODUCT_PACKAGING_ADMIN_ROLE}",
                                ],
                            )
                        ),
                        lambda lambda_f: self._storage.table.grant_read_write_data(lambda_f),
                        lambda lambda_f: self._event_bus.grant_put_events_to(lambda_f),
                        lambda lambda_f: system_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: pipelines_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                effect=aws_iam.Effect.ALLOW,
                                actions=[
                                    "ec2:DescribeImages",
                                    "ec2:DescribeImageAttribute",
                                ],
                                resources=["*"],
                            )
                        ),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                effect=aws_iam.Effect.ALLOW,
                                actions=[
                                    "aws-marketplace:SearchAgreements",
                                    # Cancel recovery reads the agreement status back.
                                    "aws-marketplace:DescribeAgreement",
                                    # Marketplace procurement: offer discovery and the agreement writes.
                                    "aws-marketplace:GetProduct",
                                    "aws-marketplace:ListPurchaseOptions",
                                    "aws-marketplace:GetOffer",
                                    "aws-marketplace:GetOfferTerms",
                                    "aws-marketplace:CreateAgreementRequest",
                                    "aws-marketplace:AcceptAgreementRequest",
                                    "aws-marketplace:CancelAgreement",
                                    # Public browse: read-only discovery on the public AMI catalog.
                                    # No money moves through these; only the agreement writes above can spend.
                                    "aws-marketplace:SearchListings",
                                    "aws-marketplace:GetListing",
                                    "aws-marketplace:SearchFacets",
                                ],
                                resources=["*"],
                            )
                        ),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                effect=aws_iam.Effect.ALLOW,
                                actions=PACKAGING_MARKETPLACE_LICENSE_MANAGER_ACTIONS,
                                resources=["*"],
                            )
                        ),
                    ],
                    reserved_concurrency=app_config.component_specific["api-lambda-reserved-concurrency"],
                    provisioned_concurrency=app_config.component_specific["api-lambda-provisioned-concurrency"],
                    timeout=aws_cdk.Duration.seconds(29),
                    memory_size=1792,
                ),
                backend_app_entrypoints.AppEntryPoint(
                    name=s2s_api_handler_name,
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/s2s_api",
                    environment={
                        "COMPONENT_S3_BUCKET_NAME": app_config.component_specific["component-s3-bucket-name"].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                        "ADMIN_ROLE": PRODUCT_PACKAGING_ADMIN_ROLE,
                        "AMI_FACTORY_AWS_ACCOUNT_ID": self.get_image_service_account_id(app_config),
                        "AMI_FACTORY_SUBNET_NAMES": ami_factory_subnet_names,
                        "IMAGE_KEY_NAME": "-".join(
                            [app_config.get_organization_prefix(), app_config.get_application_prefix(), IMAGE_KEY_NAME]
                        ),
                        "INSTANCE_PROFILE_NAME": PRODUCT_PACKAGING_INSTANCE_PROFILE_NAME,
                        "INSTANCE_SECURITY_GROUP_NAME": PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP_NAME,
                        "TOPIC_NAME": PRODUCT_PACKAGING_TOPIC_NAME,
                        "PIPELINES_CONFIGURATION_MAPPING_PARAM_NAME": pipelines_configuration_mapping.parameter_name,
                        "SYSTEM_CONFIGURATION_MAPPING_PARAM_NAME": system_configuration_mapping.parameter_name,
                        "AUDIT_LOGGING_KEY_NAME": audit_logging_key_name,
                        "API_BASE_PATH": constants.CUSTOM_DNS_S2S_API_PATH_PACKAGING,
                        "STRIP_PREFIXES": constants.CUSTOM_DNS_S2S_API_PATH_PACKAGING,
                        "DOMAIN_EVENT_BUS_ARN": self._event_bus.event_bus_arn,
                        "GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY": GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY,
                        "GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN": GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN,
                        "GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION": GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION,
                        "GSI_NAME_IMAGE_UPSTREAM_ID": GSI_NAME_IMAGE_UPSTREAM_ID,
                        "GSI_NAME_ENTITIES": GSI_NAME_ENTITIES,
                        "GSI_NAME_INVERTED_PK": GSI_NAME_INVERTED_PK,
                        "TABLE_NAME": self._storage.table.table_name,
                    },
                    permissions=[
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "secretsmanager:GetSecretValue",
                                    "secretsmanager:DescribeSecret",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[audit_logging_key_arn],
                            )
                        ),
                        lambda lambda_f: self._storage.table.grant_read_write_data(lambda_f),
                        lambda lambda_f: self._event_bus.grant_put_events_to(lambda_f),
                        lambda lambda_f: system_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: pipelines_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=["sts:AssumeRole", "sts:TagSession"],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    f"arn:aws:iam::{self.get_image_service_account_id(app_config)}:role/{PRODUCT_PACKAGING_ADMIN_ROLE}",
                                ],
                            )
                        ),
                    ],
                    reserved_concurrency=app_config.component_specific["api-lambda-reserved-concurrency"],
                    provisioned_concurrency=app_config.component_specific["api-lambda-provisioned-concurrency"],
                    timeout=aws_cdk.Duration.seconds(10),
                    memory_size=512,
                    cross_bc_api_access={
                        bounded_contexts.BoundedContext.PROJECTS: [
                            ("GET", "/internal/projects/*/clients/*"),
                        ]
                    },
                ),
                backend_app_entrypoints.AppEntryPoint(
                    name=component_version_testing_handler_name,
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/component_version_testing",
                    environment={
                        "RESOURCE_TAGS": self._resource_tags,
                        "ADMIN_ROLE": PRODUCT_PACKAGING_ADMIN_ROLE,
                        "AMI_FACTORY_AWS_ACCOUNT_ID": self.get_image_service_account_id(app_config),
                        "AMI_FACTORY_VPC_NAME": app_config.component_specific.get("ami-factory-vpc-name"),
                        "AMI_FACTORY_SUBNET_NAMES": ami_factory_subnet_names,
                        "DOMAIN_EVENT_BUS_ARN": self._event_bus.event_bus_arn,
                        "GSI_NAME_ENTITIES": GSI_NAME_ENTITIES,
                        "GSI_NAME_INVERTED_PK": GSI_NAME_INVERTED_PK,
                        "INSTANCE_PROFILE_NAME": PRODUCT_PACKAGING_INSTANCE_PROFILE_NAME,
                        "INSTANCE_SECURITY_GROUP_NAME": PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP_NAME,
                        "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
                        "SYSTEM_CONFIGURATION_MAPPING_PARAM_NAME": system_configuration_mapping.parameter_name,
                        "PIPELINES_CONFIGURATION_MAPPING_PARAM_NAME": pipelines_configuration_mapping.parameter_name,
                        "TABLE_NAME": self._storage.table.table_name,
                        "VOLUME_SIZE": str(app_config.component_specific.get("volume-size")),
                        "SSM_RUN_COMMAND_TIMEOUT": str(app_config.component_specific.get("ssm-run-command-timeout")),
                        "COMPONENT_TEST_S3_BUCKET_NAME": app_config.component_specific[
                            "component-test-s3-bucket-name"
                        ].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                    },
                    permissions=[
                        lambda lambda_f: self._storage.table.grant_read_write_data(lambda_f),
                        lambda lambda_f: self._event_bus.grant_put_events_to(lambda_f),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "sts:AssumeRole",
                                    "sts:TagSession",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    f"arn:aws:iam::{self.get_image_service_account_id(app_config)}:role/{PRODUCT_PACKAGING_ADMIN_ROLE}",
                                ],
                            )
                        ),
                        lambda lambda_f: system_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: pipelines_configuration_mapping.grant_read(lambda_f),
                    ],
                    reserved_concurrency=app_config.component_specific[
                        "component-version-testing-reserved-concurrency"
                    ],
                    provisioned_concurrency=None,
                    timeout=aws_cdk.Duration.seconds(180),
                    memory_size=1792,
                    asynchronous=True,
                ),
                backend_app_entrypoints.AppEntryPoint(
                    name=recipe_version_testing_handler_name,
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/recipe_version_testing",
                    environment={
                        "RESOURCE_TAGS": self._resource_tags,
                        "ADMIN_ROLE": PRODUCT_PACKAGING_ADMIN_ROLE,
                        "AMI_FACTORY_AWS_ACCOUNT_ID": self.get_image_service_account_id(app_config),
                        "AMI_FACTORY_VPC_NAME": app_config.component_specific.get("ami-factory-vpc-name"),
                        "AMI_FACTORY_SUBNET_NAMES": ami_factory_subnet_names,
                        "GSI_NAME_ENTITIES": GSI_NAME_ENTITIES,
                        "GSI_NAME_INVERTED_PK": GSI_NAME_INVERTED_PK,
                        "INSTANCE_PROFILE_NAME": PRODUCT_PACKAGING_INSTANCE_PROFILE_NAME,
                        "INSTANCE_SECURITY_GROUP_NAME": PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP_NAME,
                        "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
                        "SYSTEM_CONFIGURATION_MAPPING_PARAM_NAME": system_configuration_mapping.parameter_name,
                        "PIPELINES_CONFIGURATION_MAPPING_PARAM_NAME": pipelines_configuration_mapping.parameter_name,
                        "TABLE_NAME": self._storage.table.table_name,
                        "SSM_RUN_COMMAND_TIMEOUT": str(app_config.component_specific.get("ssm-run-command-timeout")),
                        "RECIPE_TEST_S3_BUCKET_NAME": app_config.component_specific[
                            "recipe-test-s3-bucket-name"
                        ].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                    },
                    permissions=[
                        lambda lambda_f: self._storage.table.grant_read_write_data(lambda_f),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "sts:AssumeRole",
                                    "sts:TagSession",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    f"arn:aws:iam::{self.get_image_service_account_id(app_config)}:role/{PRODUCT_PACKAGING_ADMIN_ROLE}",
                                ],
                            )
                        ),
                        lambda lambda_f: system_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: pipelines_configuration_mapping.grant_read(lambda_f),
                    ],
                    reserved_concurrency=app_config.component_specific["recipe-version-testing-reserved-concurrency"],
                    provisioned_concurrency=None,
                    timeout=aws_cdk.Duration.seconds(180),
                    memory_size=1792,
                    asynchronous=True,
                ),
                backend_app_entrypoints.AppEntryPoint(
                    name=domain_event_handler_name,
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/domain_event_handler",
                    environment={
                        "RESOURCE_TAGS": self._resource_tags,
                        "BUILD_LOGS_S3_BUCKET_NAME": app_config.component_specific["build-logs-s3-bucket-name"].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                        "ADMIN_ROLE": PRODUCT_PACKAGING_ADMIN_ROLE,
                        "AMI_FACTORY_AWS_ACCOUNT_ID": self.get_image_service_account_id(app_config),
                        "AMI_FACTORY_VPC_NAME": app_config.component_specific.get("ami-factory-vpc-name"),
                        "AMI_FACTORY_SUBNET_NAMES": ami_factory_subnet_names,
                        "COMPONENT_S3_BUCKET_NAME": app_config.component_specific["component-s3-bucket-name"].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                        "DOMAIN_EVENT_BUS_ARN": self._event_bus.event_bus_arn,
                        "GSI_CUSTOM_STATUS_KEY": GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY,
                        "GSI_NAME_ENTITIES": GSI_NAME_ENTITIES,
                        "GSI_NAME_INVERTED_PK": GSI_NAME_INVERTED_PK,
                        "IMAGE_KEY_NAME": "-".join(
                            [
                                app_config.get_organization_prefix(),
                                app_config.get_application_prefix(),
                                IMAGE_KEY_NAME,
                            ]
                        ),
                        "INSTANCE_PROFILE_NAME": PRODUCT_PACKAGING_INSTANCE_PROFILE_NAME,
                        "INSTANCE_SECURITY_GROUP_NAME": PRODUCT_PACKAGING_INSTANCE_SECURITY_GROUP_NAME,
                        "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
                        "RECIPE_S3_BUCKET_NAME": app_config.component_specific["recipe-s3-bucket-name"].format(
                            environment=app_config.environment,
                            image_service_account_id=self.get_image_service_account_id(app_config),
                            region=app_config.region,
                        ),
                        "PIPELINES_CONFIGURATION_MAPPING_PARAM_NAME": pipelines_configuration_mapping.parameter_name,
                        "TABLE_NAME": self._storage.table.table_name,
                        "TOPIC_NAME": PRODUCT_PACKAGING_TOPIC_NAME,
                        "SYSTEM_CONFIGURATION_MAPPING_PARAM_NAME": system_configuration_mapping.parameter_name,
                    },
                    permissions=[
                        lambda lambda_f: self._storage.table.grant_read_write_data(lambda_f),
                        lambda lambda_f: self._event_bus.grant_put_events_to(lambda_f),
                        lambda lambda_f: pipelines_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "sts:AssumeRole",
                                    "sts:TagSession",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    f"arn:aws:iam::{self.get_image_service_account_id(app_config)}:role/{PRODUCT_PACKAGING_ADMIN_ROLE}",
                                ],
                            )
                        ),
                    ],
                    reserved_concurrency=app_config.component_specific["domain-events-reserved-concurrency"],
                    provisioned_concurrency=None,
                    timeout=aws_cdk.Duration.minutes(5),
                    memory_size=1792,
                    asynchronous=True,
                ),
                backend_app_entrypoints.AppEntryPoint(
                    name=image_builder_event_handler_name,
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/image_builder_event_handler",
                    environment={
                        "RESOURCE_TAGS": self._resource_tags,
                        "ADMIN_ROLE": PRODUCT_PACKAGING_ADMIN_ROLE,
                        "DOMAIN_EVENT_BUS_ARN": self._event_bus.event_bus_arn,
                        "GSI_NAME_ENTITIES": GSI_NAME_ENTITIES,
                        "GSI_NAME_INVERTED_PK": GSI_NAME_INVERTED_PK,
                        "GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN": GSI_NAME_CUSTOM_QUERY_BY_BUILD_VERSION_ARN,
                        "GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION": GSI_NAME_CUSTOM_QUERY_BY_RECIPE_ID_AND_VERSION,
                        "GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY": GSI_NAME_CUSTOM_QUERY_BY_STATUS_KEY,
                        "GSI_NAME_IMAGE_UPSTREAM_ID": GSI_NAME_IMAGE_UPSTREAM_ID,
                        "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
                        "TABLE_NAME": self._storage.table.table_name,
                        "TOPIC_NAME": PRODUCT_PACKAGING_TOPIC_NAME,
                    },
                    permissions=[
                        lambda lambda_f: self._storage.table.grant_read_write_data(lambda_f),
                        lambda lambda_f: self._event_bus.grant_put_events_to(lambda_f),
                        lambda lambda_f: pipelines_configuration_mapping.grant_read(lambda_f),
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                actions=[
                                    "sts:AssumeRole",
                                    "sts:TagSession",
                                ],
                                effect=aws_iam.Effect.ALLOW,
                                resources=[
                                    f"arn:aws:iam::{self.get_image_service_account_id(app_config)}:role/{PRODUCT_PACKAGING_ADMIN_ROLE}",
                                ],
                            )
                        ),
                    ],
                    reserved_concurrency=app_config.component_specific["image-builder-events-reserved-concurrency"],
                    provisioned_concurrency=None,
                    timeout=aws_cdk.Duration.seconds(30),
                    memory_size=256,
                    asynchronous=True,
                ),
                backend_app_entrypoints.AppEntryPoint(
                    name=marketplace_agreement_event_handler_name,
                    app_root="app",
                    lambda_root="app/packaging",
                    entry="app/packaging/entrypoints/marketplace_agreement_event_handler",
                    environment={
                        # AWS Marketplace emits aws.agreement-marketplace events only in
                        # us-east-1 (default event bus). The Lambda hard-fails at cold
                        # start if AWS_DEFAULT_REGION is anything else — see
                        # app/packaging/entrypoints/marketplace_agreement_event_handler/config.py.
                        # VEW's `enabled-workbench-regions` is `["us-east-1"]` today, so
                        # stack.region resolves correctly. When VEW adds a second region,
                        # this Lambda must remain pinned to us-east-1 (revisit the CDK
                        # stack architecture at that point).
                        "DOMAIN_EVENT_BUS_ARN": self._event_bus.event_bus_arn,
                        "BOUNDED_CONTEXT": app_config.bounded_context_name,
                        "POWERTOOLS_SERVICE_NAME": VEW_SERVICE,
                    },
                    permissions=[
                        lambda lambda_f: self._event_bus.grant_put_events_to(lambda_f),
                        # AMI-only admission gate. The buyer-side agreement
                        # event carries no product type (detail.product is
                        # {id, title}), so the handler must call
                        # DescribeAgreement to establish it before
                        # republishing onto the domain bus. Read-only, and
                        # deliberately the only Marketplace action granted
                        # here — this Lambda is a pure observer.
                        lambda lambda_f: lambda_f.add_to_role_policy(
                            statement=aws_iam.PolicyStatement(
                                effect=aws_iam.Effect.ALLOW,
                                actions=["aws-marketplace:DescribeAgreement"],
                                resources=["*"],
                            )
                        ),
                    ],
                    reserved_concurrency=app_config.component_specific.get(
                        "marketplace-agreement-events-reserved-concurrency"
                    ),
                    provisioned_concurrency=None,
                    timeout=aws_cdk.Duration.seconds(30),
                    memory_size=256,
                    asynchronous=True,
                ),
            ],
            app_layers=[
                self._packaging_app_layer.layer,
                self._shared_app_layer.layer,
            ],
        ).with_access_token_tag(app_config.environment_config.get("role-access-token", None))

        # API Gateway for UI client access
        api_acl_arn = None
        if not provision_private_endpoint:
            api_acl_arn = aws_ssm.StringParameter.from_string_parameter_attributes(
                self,
                "ui-waf-api-acl-arn",
                parameter_name=constants.WAF_API_ACL_ARN_SSM_PARAM_NAME.format(environment=app_config.environment),
            ).string_value

        self._open_api = backend_app_openapi.BackendAppOpenApi(
            self,
            "PackagingAppOpenApi",
            app_config,
            handler=self._backend_app.app_entries_function_aliases[app_config.format_resource_name(Entrypoint.API)],
            schema_directory="app/packaging/entrypoints/api/schema/",
            schema="proserve-workbench-packaging-api-schema.yaml",
            api_version="v1",
            version_description="First release of Packaging API",
            cache_enabled=False,
            waf_acl_arn=api_acl_arn,
            custom_domain=custom_api_domain,
            base_path=constants.CUSTOM_DNS_API_PATH_PACKAGING,
            endpoint_type=(
                aws_apigateway.EndpointType.PRIVATE
                if provision_private_endpoint
                else aws_apigateway.EndpointType.REGIONAL
            ),
            vpc_endpoint=vpc_endpoint if provision_private_endpoint else None,
            cedar_policy_config=backend_app_api_auth.CedarPolicyConfig(
                cedar_schema=packaging_auth_schema.packaging_schema,
                cedar_policies=packaging_auth.packaging_bc_auth_policies,
            ),
            enable_mcp=True,
        )

        cognito_user_pool_id = aws_ssm.StringParameter.value_for_string_parameter(
            self,
            app_config.environment_config["cognito-userpool-id-ssm-param"].format(environment=app_config.environment),
        )
        self._s2s_open_api = backend_app_openapi_oauth.BackendAppOpenApiOauth(
            self,
            "ServiceIntegrationPackagingOpenApi",
            app_config,
            handler=self._backend_app.app_entries_function_aliases[s2s_api_handler_name],
            schema_directory="app/packaging/entrypoints/s2s_api/schema/",
            schema="proserve-workbench-s2s-packaging-api-schema.yaml",
            api_version="v1",
            version_description="First release of the Packaging component S2S API",
            user_pool_id=cognito_user_pool_id,
            cache_enabled=False,
            waf_acl_arn=api_acl_arn if not provision_private_endpoint else None,
            endpoint_type=(
                aws_apigateway.EndpointType.PRIVATE
                if provision_private_endpoint
                else aws_apigateway.EndpointType.REGIONAL
            ),
            vpc_endpoint=vpc_endpoint if provision_private_endpoint else None,
        )

        # Component version testing step function
        self._component_testing_state_machine = (
            component_version_testing_state_machine.ComponentVersionTestingStateMachine(
                self,
                "ComponentVersionTestingStateMachine",
                app_config=app_config,
                component_version_testing_lambda=self._backend_app.app_entries_functions[
                    component_version_testing_handler_name
                ],
            )
        )

        # Recipe version testing step function
        self._recipe_testing_state_machine = recipe_version_testing_state_machine.RecipeVersionTestingStateMachine(
            self,
            "RecipeVersionTestingStateMachine",
            app_config=app_config,
            recipe_version_testing_lambda=self._backend_app.app_entries_functions[recipe_version_testing_handler_name],
        )

        # Created one after the other. Both configure CloudWatch logging, and
        # creating them concurrently fails with "The state machine IAM Role is
        # not authorized to access the Log Destination".
        self._recipe_testing_state_machine.node.add_dependency(self._component_testing_state_machine)

        # Subscribe to domain events
        self._event_bus.l3_event_bus.subscribe_to_events(
            name="packaging-domain-events-rule",
            lambda_function=self._backend_app.app_entries_functions[domain_event_handler_name],
            events=[
                "ComponentVersionCreationStarted",
                "ComponentVersionReleaseCompleted",
                "ComponentVersionRetirementStarted",
                "ComponentVersionUpdateStarted",
                "PipelineCreationStarted",
                "PipelineRetirementStarted",
                "PipelineUpdateStarted",
                "RecipeVersionCreationStarted",
                "RecipeVersionReleaseCompleted",
                "RecipeVersionRetirementStarted",
                "RecipeVersionUpdateStarted",
                "RecipeVersionUpdateOnComponentUpdateRequested",
            ],
        )
        self._event_bus.l3_event_bus.subscribe_to_events(
            name="packaging-comp-testing-event-rule",
            state_machine=self._component_testing_state_machine.state_machine,
            events=[
                "ComponentVersionPublished",
            ],
        )
        self._event_bus.l3_event_bus.subscribe_to_events(
            name="packaging-reci-testing-event-rule",
            state_machine=self._recipe_testing_state_machine.state_machine,
            events=[
                "RecipeVersionPublished",
            ],
        )

        # Subscribe to external events
        self.subscribe_to_external_events(app_config)

        # Stack based suppressions
        cdk_nag.NagSuppressions.add_resource_suppressions_by_path(
            stack=aws_cdk.Stack.of(self),
            path="/PackagingAppStack/ComponentVersionTestingStateMachine/ComponentVersionTestingStateMachine/EventsRole/DefaultPolicy/Resource",
            suppressions=[
                cdk_nag.NagPackSuppression(
                    id="NIST.800.53.R4-IAMNoInlinePolicy",
                    reason="This is an inline policy auto-generated by CDK.",
                ),
                cdk_nag.NagPackSuppression(
                    id="NIST.800.53.R5-IAMNoInlinePolicy",
                    reason="This is an inline policy auto-generated by CDK.",
                ),
                cdk_nag.NagPackSuppression(
                    id="PCI.DSS.321-IAMNoInlinePolicy",
                    reason="This is an inline policy auto-generated by CDK.",
                ),
            ],
        )

        # Stack based suppressions
        cdk_nag.NagSuppressions.add_resource_suppressions_by_path(
            stack=aws_cdk.Stack.of(self),
            path="/PackagingAppStack/RecipeVersionTestingStateMachine/RecipeVersionTestingStateMachine/EventsRole/DefaultPolicy/Resource",
            suppressions=[
                cdk_nag.NagPackSuppression(
                    id="NIST.800.53.R4-IAMNoInlinePolicy",
                    reason="This is an inline policy auto-generated by CDK.",
                ),
                cdk_nag.NagPackSuppression(
                    id="NIST.800.53.R5-IAMNoInlinePolicy",
                    reason="This is an inline policy auto-generated by CDK.",
                ),
                cdk_nag.NagPackSuppression(
                    id="PCI.DSS.321-IAMNoInlinePolicy",
                    reason="This is an inline policy auto-generated by CDK.",
                ),
            ],
        )

        cdk_nag.NagSuppressions.add_resource_suppressions_by_path(
            stack=aws_cdk.Stack.of(self),
            path=f"/PackagingAppStack/PackagingApp/{app_config.format_resource_name(Entrypoint.API)}/BackendAppFunction/ServiceRole/DefaultPolicy/Resource",
            suppressions=[
                cdk_nag.NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason="Project and Integration IDs are not known beforehand.",
                ),
            ],
        )

        # Configure monitoring
        self.__configure_ops(app_config)

    def configure_event_buses(self, app_config: config.AppConfig, product_packaging_topic: topic.Topic):
        self._event_bus = backend_app_event_bus.BackendAppEventBus(
            self, "domain-event-bus", app_config, event_bus_name="domain-events"
        )

        self._tools_event_bus = backend_app_event_bus.BackendAppEventBus(
            self,
            "tools-integration-event-bus",
            app_config,
            event_bus_name="tools-integration-events",
        )

        self.configure_tools_integration_event_bus(app_config, product_packaging_topic)

    def __configure_ops(self, app_config: config.AppConfig):
        (
            ops_monitoring.OpsMonitoringBuilder(
                self,
                app_config.format_resource_name("ops-dashboard"),
                constants.VEW_NAMESPACE,
                VEW_SERVICE,
                app_config,
            )
            .with_lambda_functions(self._backend_app.app_entries.values())
            .with_dynamodb_table(self._storage.table)
            .with_api_gateway(self._open_api.api)
            .with_api_gateway(self._s2s_open_api.api)
            .with_step_functions(
                [
                    self._component_testing_state_machine.state_machine,
                    self._recipe_testing_state_machine.state_machine,
                ]
            )
            .with_command_monitoring(domain_module=domain)
            .with_domain_event_monitoring(domain_module=domain)
            .build()
        )

    def configure_tools_integration_event_bus(self, app_config: config.AppConfig, product_packaging_topic: topic.Topic):
        image_service_account_id = self.get_image_service_account_id(app_config)
        if image_service_account_id:
            self._tools_event_bus.allow_publish_from_account(image_service_account_id)

        # Pipe to forward events from the product packaging topic to the tools integration event bus
        topic_to_event_bus_pipe.TopicToEventBusPipe(
            self,
            "PackagingTopicToEventBusPipe",
            create_key=True,
            detail_type=constants.PRODUCT_PACKAGING_EVENTS_DETAIL_TYPE,
            description="Pipe to forward product packaging-related events from SNS to EventBridge.",
            event_bus=self._tools_event_bus.event_bus,
            input_transformation=aws_pipes_alpha.InputTransformation.from_object(
                {
                    "Type": "<$.body.Type>",
                    "MessageId": "<$.body.MessageId>",
                    "TopicArn": "<$.body.TopicArn>",
                    "Subject": "<$.body.Subject>",
                    "Message": "<$.body.Message>",
                    "Timestamp": "<$.body.Timestamp>",
                }
            ),
            pipe_name=app_config.format_resource_name("pipe"),
            resources=[],  # We fetch the resources from the message
            source=constants.PRODUCT_PACKAGING_EVENTS_SOURCE,
            topics=[product_packaging_topic.topic],
        )

    def subscribe_to_external_events(self, app_config: config.AppConfig):
        self._tools_event_bus.add_rule_with_lambda_target(
            duration_in_minutes=720,
            event_pattern=aws_events.EventPattern(
                detail_type=aws_events.Match.exact_string("Image Builder SNS notification"),
                source=aws_events.Match.prefix("Workbench Image Service"),
            ),
            lambda_function=self._backend_app.app_entries_functions[
                app_config.format_resource_name(Entrypoint.IMAGE_BUILDER_EVENTS)
            ],
            max_retries=3,
            name="image-builder-event-rule",
        )

        # AWS Marketplace agreement lifecycle events.
        #
        # These arrive on the account's default event bus in us-east-1 (AWS
        # does not emit them anywhere else). We can't use the
        # BackendAppEventBus helper here because the helper assumes VEW's
        # custom domain-events bus — the rule below sits on the default bus
        # (`event_bus` omitted). The rule's dead-letter queue comes from the
        # shared `get_dlq` helper on `l3_event_bus`, so it inherits the same
        # secure-transport policy as the other rules. That queue only holds
        # events EventBridge could not deliver to the Lambda (after the
        # target's retry_attempts / max_event_age). An event the Lambda
        # accepts but fails to process is retried by Lambda's asynchronous
        # invocation and then sent to the function's own dead-letter queue
        # (`<function-name>-dlq`, see BackendAppFunction).
        marketplace_agreement_lambda = self._backend_app.app_entries_functions[
            app_config.format_resource_name(Entrypoint.MARKETPLACE_AGREEMENT_EVENTS)
        ]
        marketplace_agreement_dlq = self._event_bus.l3_event_bus.get_dlq(name="marketplace-agreement-event-rule")
        aws_events.Rule(
            self,
            "marketplace-agreement-event-rule",
            # event_bus omitted => default bus on this account+region
            event_pattern=aws_events.EventPattern(
                source=aws_events.Match.exact_string("aws.agreement-marketplace"),
                detail_type=aws_events.Match.any_of(
                    aws_events.Match.exact_string("Purchase Agreement Created - Acceptor"),
                    aws_events.Match.exact_string("Purchase Agreement Amended - Acceptor"),
                    aws_events.Match.exact_string("Purchase Agreement Ended - Acceptor"),
                    aws_events.Match.exact_string("Purchase Agreement Ending - Acceptor"),
                    aws_events.Match.exact_string("Purchase Agreement Renewal Terms Finalized - Acceptor"),
                    aws_events.Match.exact_string("Purchase Agreement Renewal Upcoming - Acceptor"),
                ),
            ),
            rule_name=app_config.format_resource_name("marketplace-agreement-event-rule"),
            targets=[
                aws_events_targets.LambdaFunction(
                    handler=marketplace_agreement_lambda,
                    dead_letter_queue=marketplace_agreement_dlq,
                    max_event_age=aws_cdk.Duration.minutes(720),
                    retry_attempts=3,
                )
            ],
        )

    def get_image_service_account_id(self, app_config: config.AppConfig):
        image_service_account_param_name = "image-service-account-id-ssm-param"

        if not self._image_service_account_id and app_config.environment_config[image_service_account_param_name]:
            self._image_service_account_id = aws_ssm.StringParameter.from_string_parameter_name(
                self,
                "image_service_account",
                string_parameter_name=app_config.environment_config[image_service_account_param_name].format(
                    environment=app_config.environment
                ),
            ).string_value

        return self._image_service_account_id

    @property
    def backend_app(self) -> backend_app_entrypoints.BackendAppEntrypoints:
        return self._backend_app

    @property
    def internal_api(self) -> backend_app_openapi.BackendAppOpenApi | None:
        return self._open_api

    @property
    def table(self) -> aws_dynamodb.ITable | None:
        return self._storage.table

    @property
    def api(self) -> backend_app_openapi.BackendAppOpenApi:
        return self._open_api

    @property
    def s2s_api(self) -> backend_app_openapi_oauth.BackendAppOpenApiOauth:
        return self._s2s_open_api

    @property
    def packaging_table(self) -> backend_app_storage.BackendAppStorage:
        return self._storage

    @property
    def packaging_table_name(self) -> str:
        return self._storage.table_name

    @property
    def packaging_table_arn(self) -> str:
        return self._storage.table_arn

    @property
    def packaging_entry(self) -> backend_app_entrypoints.BackendAppEntrypoints:
        return self._backend_app
