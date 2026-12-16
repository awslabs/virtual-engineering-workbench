from enum import StrEnum


class ImageBuilderImageStatus(StrEnum):
    Available = "AVAILABLE"
    Failed = "FAILED"
    Cancelled = "CANCELLED"
