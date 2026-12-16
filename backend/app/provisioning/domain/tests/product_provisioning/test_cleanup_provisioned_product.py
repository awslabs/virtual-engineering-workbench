import json

import pytest
from freezegun import freeze_time

from app.provisioning.domain.aggregates import product_provisioning_aggregate
from app.provisioning.domain.command_handlers.product_provisioning import cleanup_provisioned_products
from app.provisioning.domain.commands.product_provisioning import cleanup_provisioned_products_command
from app.provisioning.domain.events.product_provisioning import (
    provisioned_product_dormant_cleanup_failed,
    provisioned_product_removal_started,
)
from app.provisioning.domain.model import product_status, provisioned_product
from app.provisioning.domain.value_objects import provisioned_product_cleanup_value_object


def _make_cleanup_command(include_error_cleanup: bool = True, error_cleanup: int = 7):
    config = {
        "pp-cleanup-alert": 7,
        "pp-cleanup": 14,
        "pp-experimental-cleanup-alert": 5,
        "pp-experimental-cleanup": 7,
    }
    if include_error_cleanup:
        config["pp-error-cleanup"] = error_cleanup
    return cleanup_provisioned_products_command.CleanupProvisionedProductsCommand(
        provisioned_product_cleanup_config=provisioned_product_cleanup_value_object.from_json_str(json.dumps(config))
    )


@pytest.fixture()
def mock_command():
    return _make_cleanup_command(include_error_cleanup=True)


@freeze_time("2023-12-15")
def test_handler_finds_dormant_provisioned_products_publish_fail_event_on_error(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
):
    # ARRANGE
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-1",
            status=product_status.ProductStatus.Stopped,
            created_by="SF44515",
            # Wrong date
            last_update_date="2023-12-32T00:00:00+00:00",
            private_ip="127.0.0.1",
            instance_id="i-1",
        )
    ]
    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )
    # ASSERT
    mock_message_bus.publish.assert_called_once_with(
        provisioned_product_dormant_cleanup_failed.ProvisionedProductDormantCleanupFailed()
    )


@freeze_time("2023-12-15")
def test_cleanup_removes_provisioning_error_older_than_error_threshold(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
):
    # ARRANGE: 8 days old > pp-error-cleanup (7)
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-1",
            status=product_status.ProductStatus.ProvisioningError,
            last_update_date="2023-12-07T00:00:00+00:00",
        )
    ]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )

    # ASSERT
    mock_message_bus.publish.assert_called_once_with(
        provisioned_product_removal_started.ProvisionedProductRemovalStarted(provisionedProductId="pp-1")
    )
    mock_unit_of_work.commit.assert_called_once()
    mock_provisioned_product_repo.update_entity.assert_called_once()
    call_kwargs = mock_provisioned_product_repo.update_entity.call_args.kwargs
    assert call_kwargs["pk"] == provisioned_product.ProvisionedProductPrimaryKey(
        projectId="proj-123", provisionedProductId="pp-1"
    )
    assert call_kwargs["entity"].status == product_status.ProductStatus.Deprovisioning
    assert call_kwargs["entity"].lastUpdatedBy == product_provisioning_aggregate.CLEANUP_ERROR_PROVISIONED_PRODUCT


@freeze_time("2023-12-15")
def test_cleanup_skips_provisioning_error_within_error_threshold(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
):
    # ARRANGE: 7 days old == pp-error-cleanup (7) -> not strictly greater
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-1",
            status=product_status.ProductStatus.ProvisioningError,
            last_update_date="2023-12-08T00:00:00+00:00",
        )
    ]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )

    # ASSERT
    mock_message_bus.publish.assert_not_called()
    mock_provisioned_product_repo.update_entity.assert_not_called()


@freeze_time("2023-12-15")
def test_cleanup_removes_experimental_provisioning_error_using_error_threshold(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
):
    # ARRANGE: 6 days old > pp-error-cleanup (5), even though pp-experimental-cleanup is 7
    command = _make_cleanup_command(error_cleanup=5)
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-exp-err",
            status=product_status.ProductStatus.ProvisioningError,
            last_update_date="2023-12-09T00:00:00+00:00",
            experimental=True,
        )
    ]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=command,
    )

    # ASSERT
    mock_message_bus.publish.assert_called_once_with(
        provisioned_product_removal_started.ProvisionedProductRemovalStarted(provisionedProductId="pp-exp-err")
    )
    mock_provisioned_product_repo.update_entity.assert_called_once()


@freeze_time("2023-12-15")
@pytest.mark.parametrize(
    "last_update_date,experimental,should_remove",
    [
        # Normal falls back to pp-cleanup (14): 10 days -> keep, 15 days -> remove
        ("2023-12-05T00:00:00+00:00", False, False),
        ("2023-11-30T00:00:00+00:00", False, True),
        # Experimental falls back to pp-experimental-cleanup (7): 8 days -> remove
        ("2023-12-07T00:00:00+00:00", True, True),
    ],
)
def test_cleanup_provisioning_error_falls_back_when_error_key_missing(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    last_update_date,
    experimental,
    should_remove,
):
    # ARRANGE
    command = _make_cleanup_command(include_error_cleanup=False)
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-1",
            status=product_status.ProductStatus.ProvisioningError,
            last_update_date=last_update_date,
            experimental=experimental,
        )
    ]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=command,
    )

    # ASSERT
    if should_remove:
        mock_message_bus.publish.assert_called_once_with(
            provisioned_product_removal_started.ProvisionedProductRemovalStarted(provisionedProductId="pp-1")
        )
        mock_provisioned_product_repo.update_entity.assert_called_once()
    else:
        mock_message_bus.publish.assert_not_called()
        mock_provisioned_product_repo.update_entity.assert_not_called()


@freeze_time("2023-12-15")
def test_cleanup_retries_provisioning_error_with_failed_operation_remove(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
):
    # ARRANGE
    pp = get_provisioned_product(
        provisioned_product_id="pp-remove-err",
        status=product_status.ProductStatus.ProvisioningError,
        last_update_date="2023-12-07T00:00:00+00:00",
    )
    pp.failedOperation = "REMOVE"
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [pp]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )

    # ASSERT
    mock_message_bus.publish.assert_called_once_with(
        provisioned_product_removal_started.ProvisionedProductRemovalStarted(provisionedProductId="pp-remove-err")
    )
    mock_provisioned_product_repo.update_entity.assert_called_once()


@freeze_time("2023-12-15")
def test_cleanup_skips_provisioning_error_with_failed_operation_update(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
):
    # ARRANGE: 30 days old (past both pp-error-cleanup 7 and pp-cleanup 14), but failed UPDATE
    # leaves a working workbench with user data.
    pp = get_provisioned_product(
        provisioned_product_id="pp-update-err",
        status=product_status.ProductStatus.ProvisioningError,
        last_update_date="2023-11-15T00:00:00+00:00",
    )
    pp.failedOperation = "UPDATE"
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [pp]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )

    # ASSERT
    mock_message_bus.publish.assert_not_called()
    mock_provisioned_product_repo.update_entity.assert_not_called()


@freeze_time("2023-12-15")
@pytest.mark.parametrize(
    "last_update_date,should_remove",
    [
        ("2023-11-30T00:00:00+00:00", True),  # 15 days > pp-cleanup (14)
        ("2023-12-01T00:00:00+00:00", False),  # 14 days == pp-cleanup (14)
    ],
)
def test_cleanup_stopped_respects_cleanup_threshold(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
    last_update_date,
    should_remove,
):
    # ARRANGE
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-stopped",
            status=product_status.ProductStatus.Stopped,
            last_update_date=last_update_date,
        )
    ]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )

    # ASSERT
    if should_remove:
        mock_message_bus.publish.assert_called_once_with(
            provisioned_product_removal_started.ProvisionedProductRemovalStarted(provisionedProductId="pp-stopped")
        )
        mock_provisioned_product_repo.update_entity.assert_called_once()
    else:
        mock_message_bus.publish.assert_not_called()
        mock_provisioned_product_repo.update_entity.assert_not_called()


@freeze_time("2023-12-15")
@pytest.mark.parametrize(
    "status",
    [
        product_status.ProductStatus.ConfigurationFailed,
        product_status.ProductStatus.InstanceError,
    ],
)
def test_cleanup_ignores_other_error_statuses(
    mock_logger,
    mock_publisher,
    mock_provisioned_products_qs,
    mock_message_bus,
    mock_unit_of_work,
    mock_provisioned_product_repo,
    get_provisioned_product,
    mock_command,
    status,
):
    # ARRANGE
    mock_provisioned_products_qs.get_all_provisioned_products.return_value = [
        get_provisioned_product(
            provisioned_product_id="pp-other-err",
            status=status,
            last_update_date="2023-11-01T00:00:00+00:00",
        )
    ]

    # ACT
    cleanup_provisioned_products.handle(
        logger=mock_logger,
        publisher=mock_publisher,
        provisioned_products_qry_srv=mock_provisioned_products_qs,
        command=mock_command,
    )

    # ASSERT
    mock_message_bus.publish.assert_not_called()
    mock_provisioned_product_repo.update_entity.assert_not_called()
