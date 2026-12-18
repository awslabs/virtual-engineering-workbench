# Remote GPU proxy

This example is the device host side of Remote GPU (rgpu): it installs `rgpu-proxy` on a Cuttlefish device host. A device started with the Proxy renders on the NVIDIA GPU of a GPU host instead of in software on the device host's CPU. The GPU host runs the [remote-gpu-server](../remote-gpu-server/) component, whose README explains how the two fit together.

It's a component-only example. It goes into the recipe of the [android-cuttlefish](../android-cuttlefish/) example, whose product template it uses unchanged.

## Files

- `component.yaml` — EC2 Image Builder component that installs the `rgpu-proxy` package of rgpu release 2.1.0 on Ubuntu 24, amd64 or arm64.

## What it installs

- `/usr/lib/rgpu/libgfxstream_backend.so`, the Proxy. It's outside the default library path, so only a device started with `LD_LIBRARY_PATH=/usr/lib/rgpu` loads it. Every other device on the host keeps the stock gfxstream backend and renders as before.
- `/etc/rgpu/proxy.env`, the settings for every device, with the GPU host's endpoint `RGPU_ENDPOINT=gpu-host.rgpu.internal:7443`.
- `rgpu-probe` (connection and handshake check), `rgpu-cert` (key and certificate request), `rgpu-cvd` (creates and starts devices through stock `cvd`) and `rgpu-doctor` (host checks). The amd64 package also has `rgpu-emu` for the Android Emulator, which this example doesn't cover.
- `/var/log/rgpu` for the Proxy's metrics, writable by the group `cvdnetwork`.
- Cuttlefish (`cuttlefish-base` and `cuttlefish-user` from the Cuttlefish apt repository), only if it isn't installed yet. Component testing needs it, because it runs on a plain Ubuntu 24 instance. In the recipe, the Android Cuttlefish component installs Cuttlefish first and this step does nothing.

The component supports amd64 and arm64. It downloads the package for the build instance's architecture from this repository's GitHub release [`rgpu-2.1.0`](https://github.com/awslabs/virtual-engineering-workbench/releases/tag/rgpu-2.1.0) and checks it against the SHA-256 it pins:

| Asset | SHA-256 |
|------|---------|
| [`rgpu-proxy_2.1.0_amd64.deb`](https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-proxy_2.1.0_amd64.deb) | `d1501a164c90745cf451419c27633cb9050ea8ee01ee17e485b595a70345ebba` |
| [`rgpu-proxy_2.1.0_arm64.deb`](https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-proxy_2.1.0_arm64.deb) | `f1818a392b23315c5d2ded254c475511672137c3d6d5c081ba10d3e83bb5c0e6` |

[The rgpu packages](../remote-gpu-server/README.md#the-rgpu-packages) lists all assets of the release.

The image holds no keys or certificates, and the validation phase checks this. Each device host creates its own key and requests its certificate after launch (Step 4).

The Proxy needs `cuttlefish-base` 1.57.0 or later and an Android 14 to 16 device image with its host package (`cvd-host_package.tar.gz`), such as the Android 15 image of the android-cuttlefish example.

## What you'll need

- The [android-cuttlefish](../android-cuttlefish/) example set up: the qemu-kvm and Android Cuttlefish components released, and the product created
- A GPU host built and launched with [remote-gpu-server](../remote-gpu-server/), through its Step 5 (the certificates)
- Internet access from the Image Builder build and test instances, which download the package from GitHub (otherwise see [Builds without internet access](#builds-without-internet-access))

## Step 1: Create the component

Follow [Step 1 of the FreeRTOS tutorial](../freertos/README.md#step-1-create-the-component) with these values:

| Field | Value |
| ------- | ------- |
| Name | `Remote GPU Proxy` |
| Description | `Renders the Cuttlefish devices of this host on a remote GPU` |
| Platform | **Linux** |
| Supported architectures | **amd64** and **arm64** |
| Supported OS version | **Ubuntu 24** |
| Software vendor | `rgpu` |
| Software version | `2.1.0` |
| YAML Definition | the contents of [`component.yaml`](component.yaml) |

The component has no dependencies. Wait for **Validated**, then release the version.

## Step 2: Add it to the Android Cuttlefish image

1. Create a new version of the Android Cuttlefish recipe with three components, in this order:

   1. qemu-kvm
   2. Android Cuttlefish
   3. Remote GPU Proxy

   The Proxy must come after Cuttlefish, so that its metrics directory gets the group `cvdnetwork`.

2. Build the image with the recipe version, as before, on `c8i.2xlarge` or `m8i.2xlarge`.
3. Create a new version of the Android Cuttlefish product with the new AMI and the same [`product.yaml`](../android-cuttlefish/product.yaml), then launch it.

At boot, the product starts the device as before, in software. Step 5 restarts it on the remote GPU.

For an arm64 device host, such as a Graviton metal instance, use an arm64 recipe with an arm64 Cuttlefish image instead. Steps 3 to 6 are the same.

## Step 3: Point the device host at the GPU host

Connect to the device host as `ubuntu`, as in [Connect to the device](../android-cuttlefish/README.md#connect-to-the-device). Get the GPU host's private IP from its **View details** → **General configuration** → **Private IP**, then map the endpoint's name to it and check the connection:

```bash
echo "<GPU host private IP> gpu-host.rgpu.internal" | sudo tee -a /etc/hosts
timeout 5 bash -c '</dev/tcp/gpu-host.rgpu.internal/7443' && echo "rgpu-server reachable"
```

The GPU host's security group admits tcp/7443 from the user security group, which this device host carries. To use another host name, set `RGPU_ENDPOINT` in `/etc/rgpu/proxy.env`, and use the same name for the server certificate on the GPU host.

## Step 4: Create a client certificate

Each device is a Cuttlefish group, and each running device is one session with its own UUID. The UUID goes into the client certificate (`URI:rgpu://session/<uuid>`) and into `RGPU_SESSION_ID`, and `rgpu-cert` keeps the two the same. For a device named `rgpu`:

1. On the device host, create the session, the key and the certificate signing request:

   ```bash
   rgpu-cert request rgpu
   ```

   It writes the request to `~/.config/rgpu/rgpu/tls/request.csr`, and `RGPU_SESSION_ID` and `RGPU_TLS_DIR` to `~/.config/rgpu/rgpu.env`. The key never leaves the device host.

2. Copy `request.csr` to the GPU host. It's short PEM text: `cat` it in one SSH session and paste it into a file in the other.
3. On the GPU host, sign it:

   ```bash
   sudo rgpu-cert sign request.csr     # writes ./<uuid>.crt and ./ca.crt
   ```

4. Copy `<uuid>.crt` and `ca.crt` back to the device host the same way, and install them:

   ```bash
   rgpu-cert install rgpu <uuid>.crt ca.crt
   ```

   `install` refuses a certificate for another session or another key, and one that doesn't verify against `ca.crt`.

Check the certificate and the connection:

```bash
rgpu-cvd check rgpu
. ~/.config/rgpu/rgpu.env
rgpu-probe --handshake --endpoint=gpu-host.rgpu.internal:7443 --tls_dir="$RGPU_TLS_DIR" --session_id="$RGPU_SESSION_ID"
rgpu-doctor
```

The probe prints the protocol revision, the features and the versions a session would run with. The GPU host then logs `refused session <uuid>: gfxstream rgpu-probe-handshake-only isn't on server ...`. That line is the probe's check, not an error.

Client certificates last 7 days. To renew one, repeat steps 1 to 4: the device keeps its session ID, and the old certificate keeps working until `install` replaces it. The server ends a session when its client certificate expires, so restart the device (Step 5) after `install`.

## Step 5: Start the device on the remote GPU

Stop the device the product started at boot, then start it again with the Proxy. The paths are those of the android-cuttlefish example:

```bash
cd /opt/android-cuttlefish/cf
HOME=$PWD ./bin/stop_cvd

set -a; . /etc/rgpu/proxy.env; . ~/.config/rgpu/rgpu.env; set +a
export LD_LIBRARY_PATH=/usr/lib/rgpu RGPU_PROXY_MODE=cuttlefish
HOME=$PWD ./bin/launch_cvd --daemon \
  --report_anonymous_usage_stats=n \
  --start_webrtc=true \
  --enable_sandbox=false \
  --gpu_mode=gfxstream_guest_angle_host_swiftshader
```

- `LD_LIBRARY_PATH` makes crosvm load the Proxy instead of the stock backend. The Proxy reads its `RGPU_*` settings from the environment that `launch_cvd` passes on.
- `--gpu_mode=gfxstream_guest_angle_host_swiftshader` is a gfxstream mode that `launch_cvd` accepts on a host without a GPU. With the Proxy loaded, the gfxstream work goes to the GPU host.
- A device started without these variables renders in software again.

For devices you manage with `cvd` and a device config, `rgpu-cvd create <group> --image-dir DIR` does the same: it derives the group's config from `~/cvd-spec.json` and runs `cvd create` with the settings. Then use `rgpu-cvd start`, `stop` and `rm`, not plain `cvd start`, which picks the software GPU mode again.

## Step 6: Check that the device renders on the GPU

```bash
ADB=/opt/android-cuttlefish/cf/bin/adb
$ADB connect localhost:6520
$ADB -s localhost:6520 shell getprop sys.boot_completed     # 1
$ADB -s localhost:6520 shell dumpsys SurfaceFlinger | grep '^GLES:'
# GLES: Google Inc. (NVIDIA), ANGLE (NVIDIA, Vulkan ... (NVIDIA Tesla T4 ...)), OpenGL ES 3.2
```

If `GLES:` shows `SwiftShader Device`, the device renders on the device host: crosvm didn't load the Proxy. The Proxy logs one `rgpu: session:` line per session, and otherwise only errors, as `rgpu:` lines in the device's launcher log:

```bash
grep 'rgpu:' /opt/android-cuttlefish/cf/cuttlefish/instances/cvd-1/logs/launcher.log
```

On the GPU host, `grep session_start /var/log/rgpu-server.err` lists the sessions with both package versions, and `grep "session ends" /var/log/rgpu-server.err` shows why sessions ended.

## Settings

`/etc/rgpu/proxy.env` holds the settings for every device, and `~/.config/rgpu/<group>.env` those of one device; the later file wins. `rgpu-cvd env <group>` prints what a device gets.

| Variable | Meaning |
|---|---|
| `RGPU_ENDPOINT` | `host:port` of `rgpu-server`. The Proxy checks the server certificate against this host name. |
| `RGPU_SERVER_NAME` | Optional. The name the server certificate must carry, if it isn't the endpoint's host. |
| `RGPU_SESSION_ID`, `RGPU_TLS_DIR` | The device's session UUID and the directory with its `tls.crt`, `tls.key` and `ca.crt`. `rgpu-cert request` writes both. |
| `RGPU_RING_SPIN_US` | Optional. How long, in microseconds (at most 100000), an idle command ring keeps polling before it sleeps, so the guest writes without notifying the host. Costs a CPU core per busy ring for that long. |
| `RGPU_RING_RENDERING` | Optional. `1` lets an awake ring tell the guest it's rendering, so the guest's flushes stop notifying the host. Best with `RGPU_RING_SPIN_US`. |

## Builds without internet access

If the build and test instances can't reach GitHub, put the package for your architecture into the VEW artifacts storage bucket, as in [remote-gpu-server](../remote-gpu-server/README.md#builds-without-internet-access):

```bash
curl -fLO https://github.com/awslabs/virtual-engineering-workbench/releases/download/rgpu-2.1.0/rgpu-proxy_2.1.0_amd64.deb
aws s3 cp rgpu-proxy_2.1.0_amd64.deb s3://proserve-wb-artifacts-storage-dev/rgpu/2.1.0/
```

Then replace the `DownloadRgpuProxy` step in a copy of `component.yaml` with an S3 download to the same file. The next step still checks the SHA-256:

```yaml
      - name: DownloadRgpuProxy
        action: S3Download
        inputs:
          - source: s3://proserve-wb-artifacts-storage-dev/rgpu/2.1.0/rgpu-proxy_2.1.0_amd64.deb
            destination: '{{ RgpuProxyDeb }}'
            overwrite: true
```

Such a copy installs only that architecture's package, so give the component only that architecture.
