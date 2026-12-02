import assertpy
import pytest

from app.publishing.domain.exceptions import domain_exception
from app.publishing.domain.model import version
from app.publishing.domain.read_models import ami


def _ami(root_volume_size_gb):
    return ami.Ami(
        projectId="proj-12345",
        amiId="ami-023c04780e65e723c",
        amiName="Test Ami",
        createDate="2024-03-06T00:00:00+00:00",
        lastUpdateDate="2024-03-06T00:00:00+00:00",
        rootVolumeSizeGb=root_volume_size_gb,
    )


def _volume_size(default=None, allowed=None, minimum=None):
    return version.VersionParameter(
        parameterKey="VolumeSize",
        defaultValue=default,
        parameterConstraints=version.ParameterConstraints(allowedValues=allowed, minValue=minimum),
    )


@pytest.mark.parametrize(
    "parameter,too_small",
    [
        (_volume_size(default="50", allowed=["50"]), "50"),
        (_volume_size(default="100", allowed=["50", "100"]), "50"),
        (_volume_size(default="100", minimum="30"), "30"),
    ],
)
def test_check_volume_size_refuses_any_offered_size_below_the_root_volume(parameter, too_small):
    with pytest.raises(domain_exception.DomainException) as e:
        _ami(100).check_volume_size([parameter])

    assertpy.assert_that(str(e.value)).contains(f"offers {too_small} GB", "needs at least 100 GB")


@pytest.mark.parametrize(
    "ami_root,parameters",
    [
        (100, [_volume_size(default="100", allowed=["100", "200"], minimum="100")]),
        (None, [_volume_size(default="50", allowed=["50"])]),
        (100, [version.VersionParameter(parameterKey="InstanceType", defaultValue="m8i.xlarge")]),
        (100, None),
    ],
)
def test_check_volume_size_accepts_a_fitting_or_unknown_size(ami_root, parameters):
    _ami(ami_root).check_volume_size(parameters)
