# Remote GPU server

Cuttlefish device hosts usually have no GPU, for example Graviton metal instances or Intel instances with nested virtualization, so their devices render in software. Software rendering takes CPU cores away from the devices and is slow. Remote GPU (rgpu) moves the rendering of a device to the NVIDIA GPU of a separate host. The device host runs `rgpu-proxy`, which takes the place of the gfxstream backend that crosvm loads and sends the device's GPU work over the network. The GPU host runs `rgpu-server`, which renders each device in its own sandboxed worker with the real gfxstream backend on NVIDIA Vulkan. Cuttlefish and the device image stay stock.

```text
device host (no GPU)                                       GPU host (g4dn, NVIDIA T4)
crosvm ─ libgfxstream_backend.so (rgpu-proxy) ──mTLS, tcp/7443──▶ rgpu-server
                                                                   └ sandboxed worker per device
```

This example is the GPU host side. It's a component-only example: there's no product template, but Step 3 shows how to adapt the [FreeRTOS template](../freertos/product.yaml). The device host side is the [remote-gpu-proxy](../remote-gpu-proxy/) component.

## Files

- `component.yaml` — EC2 Image Builder component that installs the NVIDIA 580 server driver and the `rgpu-server` package of rgpu release 2.1.0 on Ubuntu 24 (amd64), and fetches the gfxstream backends that `rgpu-server` renders with.

## What it installs

- The NVIDIA `580-server` driver, built with DKMS for the running kernel, with its Vulkan driver, its X driver and `vulkan-tools`/`mesa-utils`. The `nvidia`, `nvidia_uvm`, `nvidia_drm` (with `modeset=1`) and `tls` modules load at boot.
- The driver is pinned to the image: its packages are held and excluded from unattended-upgrades. An upgraded driver under the old loaded kernel module would make every new session fail until the next reboot. Everything else, the kernel included, keeps updating, and a new driver comes with a new image.
- nouveau is kept from loading by the initramfs of every installed kernel, so the NVIDIA driver gets the GPU at the first boot of an instance launched from the image.
- The `rgpu-server` package, checked against its SHA-256: the server and its systemd unit, the memory-cap Vulkan layer that limits each worker's GPU memory, a headless X server per GPU, `rgpu-cert` (certificates), `rgpu-doctor` (host checks) and `rgpu-cuttlefish-fetch`. It also has the VkDevice pool, which is off by default (see [Settings](#settings)).
- The gfxstream backends of `cuttlefish-base` 1.57.0 and 1.57.14, in `/usr/lib/rgpu/gfxstream/<commit>/`. The `rgpu-server` package holds no binaries of Google's. Instead, `rgpu-cuttlefish-fetch` downloads the two `cuttlefish-base` packages from Google's Cuttlefish apt repository during the build. It checks each against the SHA-256 the `rgpu-server` package lists, then copies the backends out of them. Each package's copyright goes into `/usr/share/doc/rgpu-server/gfxstream/<commit>/`. The image keeps the backends, not the packages.
- `/etc/rgpu/server.env` with `RGPU_GPU_MEMORY_MIB=15360` (the T4's memory that all sessions share) and `RGPU_ALLOW_EXECUTABLE_MEMORY=true` (NVIDIA's shader compiler needs it).
- `rgpu-gpu-clocks.service`, which locks the graphics clock to its maximum at every boot, and a raised open-files limit for the server and its workers.

The image holds no keys or certificates, and the validation phase checks this. Each GPU host creates its own CA and server certificate after launch (Step 5). Until then, `rgpu-server` accepts no connections.

The build instance needs no GPU: the driver is built but not loaded, and the validation phase doesn't use the GPU.

The GPU host serves Cuttlefish devices only. `rgpu-server` can also serve Android Emulator sessions, once `sudo rgpu-emulator-fetch --accept-android-sdk-license` has downloaded the emulator build from Google. That flag accepts the Android SDK License Agreement on your behalf. This example doesn't run it.

## The rgpu packages

The packages are assets of this repository's GitHub release [`rgpu-2.1.0`](https://github.com/awslabs/virtual-engineering-workbench/releases/tag/rgpu-2.1.0), next to a `SHA256SUMS` file. The component downloads its package from there during the build and checks it against the SHA-256 it pins, so a changed asset fails the build.

| Asset | SHA-256 |
|------|---------|
| [`rgpu-server_2.1.0_amd64.deb`](https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-server_2.1.0_amd64.deb) | `e945d621677db285b3b56f3cf130dc0e6a74beee2fd173f58feee709981547d8` |
| [`rgpu-proxy_2.1.0_amd64.deb`](https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-proxy_2.1.0_amd64.deb) | `d1501a164c90745cf451419c27633cb9050ea8ee01ee17e485b595a70345ebba` |
| [`rgpu-proxy_2.1.0_arm64.deb`](https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-proxy_2.1.0_arm64.deb) | `f1818a392b23315c5d2ded254c475511672137c3d6d5c081ba10d3e83bb5c0e6` |
| [`SHA256SUMS`](https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/SHA256SUMS) | the SHA-256s of the three packages |

The packages hold only rgpu's own binaries. Since rgpu 2.0.0, the GPU host gets the gfxstream backends from Google's `cuttlefish-base` packages (see [What it installs](#what-it-installs)).

## What you'll need

- A deployed VEW platform with product contributor permissions, and a technology with an onboarded account, as in the [FreeRTOS tutorial](../freertos/README.md#what-youll-need)
- Internet access from the Image Builder build and test instances. They download the package from GitHub and the `cuttlefish-base` packages from Google's Cuttlefish apt repository (`us-apt.pkg.dev`). Otherwise, see [Builds without internet access](#builds-without-internet-access).
- An On-Demand quota for G instances in the account and region where the GPU host runs: the Service Quotas value *Running On-Demand G and VT instances* must be at least 4 vCPUs for one `g4dn.xlarge`

## Step 1: Create the component

Follow [Step 1 of the FreeRTOS tutorial](../freertos/README.md#step-1-create-the-component) with these values:

| Field | Value |
| ------- | ------- |
| Name | `Remote GPU Server` |
| Description | `Renders Cuttlefish devices of other hosts on an NVIDIA GPU` |
| Platform | **Linux** |
| Supported architectures | **amd64** |
| Supported OS version | **Ubuntu 24** |
| Software vendor | `rgpu` |
| Software version | `2.1.0` |
| YAML Definition | the contents of [`component.yaml`](component.yaml) |

The component has no dependencies. Wait for **Validated**, then release the version.

## Step 2: Build the image

Follow Steps 2 and 3 of the [FreeRTOS tutorial](../freertos/README.md#step-2-create-the-recipe): a recipe `Remote GPU server` (Linux, amd64, Ubuntu 24) with the **Remote GPU Server** component, then a pipeline with build instance type **m8i.2xlarge**. The build compiles the NVIDIA kernel module, so it takes longer than the FreeRTOS build.

## Step 3: Publish the product

Follow [Step 4 of the FreeRTOS tutorial](../freertos/README.md#step-4-publish-the-product) with the AMI from Step 2. Use a copy of the FreeRTOS [`product.yaml`](../freertos/product.yaml) as the template, with three changes:

1. **Instance type.** Replace the `m8i.xlarge` entries of the `InstanceType` parameter and its `OptionLabels`/`OptionWarnings` with a GPU instance type:

   ```yaml
   InstanceType:
     AllowedValues: ["g4dn.xlarge"]
     Default: "g4dn.xlarge"
   ```

   ```yaml
   OptionLabels:
     g4dn.xlarge: "GPU: 4 vCPU, 16.0 GiB RAM, 1 NVIDIA T4"
   ```

2. **Security group.** Replace the two `SecurityGroupIngress` rules with one rule for the rgpu port. The source is the user security group, which every workbench and virtual target of the same user carries:

   ```yaml
   SecurityGroupIngress:
     - SourceSecurityGroupId: !Ref UserSecurityGroupId
       Description: rgpu-server, from the user's device hosts
       FromPort: 7443
       ToPort: 7443
       IpProtocol: tcp
   ```

   Don't add a CIDR rule for port 7443. See [Network exposure](#network-exposure).

3. **User data.** Remove the `UserData` property: `rgpu-server` starts at boot by itself.

## Step 4: Launch and check the GPU host

Launch the product as in [Step 5 of the FreeRTOS tutorial](../freertos/README.md#step-5-launch-the-virtual-target) and connect to it with SSH ([Step 6](../freertos/README.md#step-6-connect)). Then check the driver and the server:

```bash
nvidia-smi                       # lists the Tesla T4
vulkaninfo --summary | grep -i deviceName
sudo rgpu-doctor                 # one line per check: ok, warn or FAIL
grep 'gfxstream versions' /var/log/rgpu-server.err
# gfxstream versions: 6e68776cefbe1f1a662bb7321aa98e5348e8c062, 7c0c660288202e5e4087de36c38648a8ca987364
```

The two versions are the gfxstream backends of `cuttlefish-base` 1.57.0 and 1.57.14. The server serves every device with the newer one.

At this point `rgpu-doctor` fails its certificate check, and `/var/log/rgpu-server.err` says `no usable server certificate in /etc/rgpu/tls yet`: the server retries every 10 seconds and accepts no connections until Step 5. On a T4, `rgpu-doctor` also warns `dmem: dmem.capacity doesn't list the GPU`. That's expected: the NVIDIA driver doesn't register its memory with the kernel, so the memory-cap layer and a watchdog limit each worker instead.

## Step 5: Create the certificates

`rgpu-server` accepts only mTLS connections: every device presents a client certificate signed by the GPU host's CA. `rgpu-cert` creates a development CA and the certificates:

```bash
sudo rgpu-cert ca-init                         # the CA, in /etc/rgpu/pki (root only)
sudo rgpu-cert server gpu-host.rgpu.internal   # the server certificate, in /etc/rgpu/tls
grep listening /var/log/rgpu-server.err        # listening on 0.0.0.0:7443
```

- The server certificate's name must be the host name the devices connect to. The device hosts' default endpoint is `gpu-host.rgpu.internal:7443`, which [remote-gpu-proxy](../remote-gpu-proxy/README.md#step-3-point-the-device-host-at-the-gpu-host) maps to this host's private IP.
- Each device host sends a certificate signing request for each device, which you sign here with `sudo rgpu-cert sign request.csr` ([remote-gpu-proxy, Step 4](../remote-gpu-proxy/README.md#step-4-create-a-client-certificate)).
- The development CA lasts 365 days, and the server and client certificates last 7 days. To renew the server certificate, run `sudo rgpu-cert server gpu-host.rgpu.internal` again: the server loads the new one at its next connection. `rgpu-doctor` warns when a certificate expires within 2 days.
- For production, use your own PKI: put `tls.crt`, `tls.key` and `ca.crt` into `/etc/rgpu/tls`, readable by the group `rgpu`.

## Network exposure

- `rgpu-server` listens on all interfaces on tcp/7443. The security group of Step 3 admits only the user's own instances to that port, so instances of other users and anything outside the VPC can't reach it.
- mTLS encrypts every session and authenticates every device: the server starts a session only for a client certificate from its CA.
- `rgpu-server` also has a plain-TCP mode (`RGPU_ENCRYPT=false` on both sides), with neither encryption nor authentication. With it, any host that reaches port 7443 can start a session on the GPU, so only the security group protects the server. This example doesn't use it.

## Settings

The server reads `/etc/rgpu/server.env`. Every `rgpu-server` flag has a variable: `--foo-bar` is `RGPU_FOO_BAR`. After a change, run `sudo systemctl restart rgpu-server`. A restart ends every session.

| Variable | Default | Meaning |
|---|---|---|
| `RGPU_GPU_MEMORY_MIB` | `15360` here | GPU memory all sessions share. For another GPU, set the `GpuMemoryMib` constant to its memory (`nvidia-smi --query-gpu=memory.total --format=csv`) in a new component version. |
| `RGPU_WORKER_CAP_MIB` | `2048` | Each device's GPU memory limit. Raise it for devices with several or large displays. Each session reserves this cap plus a small driver allowance from `RGPU_GPU_MEMORY_MIB`. |
| `RGPU_GPU_HOST` | host name | The `GpuHost` dimension of the server's metrics. |
| `ANDROID_EMU_VK_LOADER_PATH` | unset | `/usr/lib/rgpu/librgpu_vk_pool.so` turns on the VkDevice pool. The pool keeps the Vulkan instances and devices that Android apps destroy, and hands them to the next app that creates the same ones, so an app doesn't wait for the driver to create a device. It has been measured with only one device per GPU host: with more devices on one T4, creating a Vulkan device failed. |

Logs: `/var/log/rgpu-server.err` holds the log, with an `event=session_start` line per session. `/var/log/rgpu-server.out` holds capacity metrics in CloudWatch embedded metric format.

## Builds without internet access

If the build and test instances can't reach GitHub and Google's Cuttlefish apt repository, put the packages into the VEW artifacts storage bucket, which they can read. The bucket is `<ORG_PREFIX>-<APP_PREFIX>-artifacts-storage-<ENVIRONMENT>` in the account VEW is deployed to. With the default prefixes, that's `proserve-wb-artifacts-storage-dev` for the `dev` environment. You need three packages: `rgpu-server`, and the two `cuttlefish-base` packages its `/usr/share/rgpu/gfxstream.list` names, under the file names of their URLs:

```bash
BUCKET=s3://proserve-wb-artifacts-storage-dev/rgpu/2.1.0
CF=https://us-apt.pkg.dev/projects/android-cuttlefish-artifacts/pool/android-cuttlefish
curl -fLO https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-server_2.1.0_amd64.deb
curl -fLO "$CF/cuttlefish-base_1.57.0_amd64_53ea4e089e7561f5ce7788bf588adbda.deb"
curl -fLO "$CF/cuttlefish-base_1.57.14_amd64_7d2f94796e6e16600a6ea5876ec70dfb.deb"
aws s3 cp rgpu-server_2.1.0_amd64.deb "$BUCKET/"
aws s3 cp cuttlefish-base_1.57.0_amd64_53ea4e089e7561f5ce7788bf588adbda.deb "$BUCKET/cuttlefish-base/"
aws s3 cp cuttlefish-base_1.57.14_amd64_7d2f94796e6e16600a6ea5876ec70dfb.deb "$BUCKET/cuttlefish-base/"
```

In a copy of `component.yaml`, replace two steps:

- Replace `DownloadRgpuServer` with an S3 download to the same file. The next step still checks the SHA-256.
- Replace `FetchGfxstreamBackends` with an S3 download of the `cuttlefish-base` packages and `rgpu-cuttlefish-fetch --from`, which takes them from a directory instead of downloading them. It checks them against the same SHA-256s.

```yaml
      - name: DownloadRgpuServer
        action: S3Download
        inputs:
          - source: s3://proserve-wb-artifacts-storage-dev/rgpu/2.1.0/rgpu-server_2.1.0_amd64.deb
            destination: '{{ RgpuServerDeb }}'
            overwrite: true
```

```yaml
      - name: DownloadCuttlefishBase
        action: S3Download
        inputs:
          - source: s3://proserve-wb-artifacts-storage-dev/rgpu/2.1.0/cuttlefish-base/cuttlefish-base_1.57.0_amd64_53ea4e089e7561f5ce7788bf588adbda.deb
            destination: /tmp/rgpu-cuttlefish-base/cuttlefish-base_1.57.0_amd64_53ea4e089e7561f5ce7788bf588adbda.deb
            overwrite: true
          - source: s3://proserve-wb-artifacts-storage-dev/rgpu/2.1.0/cuttlefish-base/cuttlefish-base_1.57.14_amd64_7d2f94796e6e16600a6ea5876ec70dfb.deb
            destination: /tmp/rgpu-cuttlefish-base/cuttlefish-base_1.57.14_amd64_7d2f94796e6e16600a6ea5876ec70dfb.deb
            overwrite: true

      - name: FetchGfxstreamBackends
        action: ExecuteBash
        inputs:
          commands:
            - set -euo pipefail
            - rgpu-cuttlefish-fetch --from /tmp/rgpu-cuttlefish-base
            - rm -rf /tmp/rgpu-cuttlefish-base
```

A later rgpu release may list other `cuttlefish-base` versions: take them from its `gfxstream.list`.

## Updating

The NVIDIA driver changes only with a new image: change `NvidiaBranch` in a new component version, then build a new image. A new rgpu release comes as a new GitHub release (see below): create new component versions with its `RgpuReleaseUrl`, file names and SHA-256 values. `FetchGfxstreamBackends` fetches the gfxstream versions that the new package lists. Update the GPU hosts before the device hosts: a newer server serves the Proxies of older releases.

### Publishing an rgpu release (maintainers)

The components download from the release, so publish it before the change that points the components at it is merged. Copy the release's three packages to short names, write `SHA256SUMS`, and create the GitHub release:

```bash
V=2.2.0   # the new rgpu release
cp rgpu-server_$V+git*_amd64.deb rgpu-server_${V}_amd64.deb
cp rgpu-proxy_$V+git*_amd64.deb rgpu-proxy_${V}_amd64.deb
cp rgpu-proxy_$V+git*_arm64.deb rgpu-proxy_${V}_arm64.deb
sha256sum rgpu-server_${V}_amd64.deb rgpu-proxy_${V}_amd64.deb rgpu-proxy_${V}_arm64.deb > SHA256SUMS
gh release create "rgpu-$V" --repo awslabs/virtual-engineering-workbench --target main --title "rgpu $V" \
  --notes "Remote GPU packages for the remote-gpu-server and remote-gpu-proxy examples." \
  rgpu-server_${V}_amd64.deb rgpu-proxy_${V}_amd64.deb rgpu-proxy_${V}_arm64.deb SHA256SUMS
```

Then update the release URL, the file names and the SHA-256s from `SHA256SUMS` in both components, in this README's [package table](#the-rgpu-packages) and in the remote-gpu-proxy README.
