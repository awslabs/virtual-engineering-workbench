from typing import Optional

from pydantic import Field

from app.publishing.domain.exceptions import domain_exception
from app.publishing.domain.model import marketplace_metadata, version
from app.publishing.domain.read_models import component_version_detail
from app.shared.adapters.unit_of_work_v2 import unit_of_work


class AmiPrimaryKey(unit_of_work.PrimaryKey):
    amiId: str = Field(..., title="AmiId")


class Ami(unit_of_work.Entity):
    projectId: str = Field(..., title="ProjectId")
    amiId: str = Field(..., title="AmiId")
    amiName: str = Field(..., title="AmiName")
    amiDescription: str | None = Field(None, title="AmiDescription")
    componentVersionDetails: list[component_version_detail.ComponentVersionDetail] | None = Field(
        None, title="ComponentVersionDetails"
    )
    osVersion: str | None = Field(None, title="OsVersion")
    platform: str | None = Field(None, title="Platform")
    architecture: str | None = Field(None, title="Architecture")
    integrations: list[str] = Field([], title="integrations")
    createDate: str = Field(..., title="CreateDate")
    lastUpdateDate: str = Field(..., title="LastUpdateDate")
    imageSource: Optional[str] = Field(None, title="ImageSource")
    marketplaceMetadata: Optional[marketplace_metadata.MarketplaceMetadata] = Field(None, title="MarketplaceMetadata")
    rootVolumeSizeGb: Optional[int] = Field(None, title="RootVolumeSizeGb")

    def check_volume_size(self, parameters: list[version.VersionParameter] | None) -> None:
        """Refuses a template whose VolumeSize parameter offers less than this AMI's root volume.

        Checks the default, every allowed value and the minimum. AMIs recorded before the size was
        stored, and templates without a VolumeSize parameter, are not checked.

        Raises:
            DomainException: when any of those sizes is below rootVolumeSizeGb.
        """
        if not self.rootVolumeSizeGb:
            return
        volume_size = next((p for p in parameters or [] if p.parameterKey == "VolumeSize"), None)
        if not volume_size:
            return
        constraints = volume_size.parameterConstraints or version.ParameterConstraints()
        offered = [volume_size.defaultValue, constraints.minValue, *(constraints.allowedValues or [])]
        too_small = sorted(
            {int(size) for size in offered if size and size.isdigit() and int(size) < self.rootVolumeSizeGb}
        )
        if too_small:
            raise domain_exception.DomainException(
                f"The template's VolumeSize offers {', '.join(map(str, too_small))} GB, but AMI {self.amiId} "
                f"needs at least {self.rootVolumeSizeGb} GB. Set the VolumeSize Default, AllowedValues and "
                f"MinValue to {self.rootVolumeSizeGb} or more."
            )
