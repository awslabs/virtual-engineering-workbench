from pydantic import BaseModel, Field


class SessionCredentials(BaseModel):
    accessKeyId: str = Field(..., title="AccessKeyId")
    secretAccessKey: str = Field(..., title="SecretAccessKey")
    sessionToken: str = Field(..., title="SessionToken")
    instanceId: str = Field(..., title="InstanceId")
    region: str = Field(..., title="Region")


# The Command document, in each workbench account, that lets an SSH public key log in to a workbench for five minutes.
# Session credentials may run it on their own instance, so a client that connects over AWS-StartSSHSession can bring
# its own key instead of the product's.
SSH_PUBLIC_KEY_DOCUMENT = "VEW-SshPublicKey"
