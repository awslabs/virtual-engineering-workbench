from aws_cdk.assertions import Match

from infra.backend.tests.test_product_packaging_build_logs_bucket import _template


def test_cancelled_images_reach_the_product_packaging_topic():
    template = _template()

    template.has_resource_properties(
        "AWS::Events::Rule",
        {
            "EventPattern": {
                "source": ["aws.imagebuilder"],
                "detail-type": ["EC2 Image Builder Image State Change"],
                "detail": {"state": {"status": ["CANCELLED"]}},
            },
            "Targets": [
                Match.object_like(
                    {
                        "Arn": {"Ref": Match.string_like_regexp("ProductPackagingTopic")},
                        "InputTransformer": {
                            "InputPathsMap": {"resources-0-": "$.resources[0]"},
                            "InputTemplate": '{"arn":<resources-0->,"state":{"status":"CANCELLED"}}',
                        },
                    }
                )
            ],
        },
    )
    template.has_resource_properties(
        "AWS::SNS::TopicPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": "sns:Publish",
                                "Effect": "Allow",
                                "Principal": {"Service": "events.amazonaws.com"},
                            }
                        )
                    ]
                )
            }
        },
    )
    template.has_resource_properties(
        "AWS::KMS::Key",
        {
            "KeyPolicy": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": ["kms:Decrypt", "kms:GenerateDataKey*"],
                                "Principal": {"Service": "events.amazonaws.com"},
                            }
                        )
                    ]
                )
            }
        },
    )
