from typing import Literal, Optional

from pydantic import ConfigDict, Field

from app.packaging.domain.model.component import component_version_detail
from app.shared.adapters.message_bus import message_bus


class ImageRegistrationCompleted(message_bus.Message):
    event_name: Literal["ImageRegistrationCompleted"] = Field("ImageRegistrationCompleted", alias="eventName")
    projectId: str = Field(..., alias="projectId")
    amiDescription: str = Field(..., title="amiDescription")
    amiId: str = Field(..., title="amiId")
    amiName: str = Field(..., title="amiName")
    componentsVersionsDetails: list[component_version_detail.ComponentVersionDetail] = Field(
        ..., title="componentsVersionsDetails"
    )
    retiredAmiIds: list[str] = Field(..., title="retiredAmiIds")
    osVersion: str = Field(..., title="osVersion")
    platform: str = Field(..., title="platform")
    architecture: str = Field(..., title="architecture")
    integrations: list[str] = Field([], title="integrations")
    rootVolumeSizeGb: Optional[int] = Field(None, title="rootVolumeSizeGb")
    createDate: str = Field(..., title="createDate")
    # License data when the image was built on an AWS Marketplace AMI.
    marketplaceMetadata: Optional[dict] = Field(None, title="marketplaceMetadata")
    model_config = ConfigDict(populate_by_name=True)
