# Connect to a product

Once your product is in **Running** state, there are up to five ways to connect: DCV in the browser, the DCV desktop client, RDP, SSH, or Session Manager. DCV and RDP give you a full graphical desktop; SSH gives you a terminal. The portal shows only the options that are enabled:

- **DCV** appears only when the product's `DCVConnectionOptions` feature toggle is on (set in the product template's `FeatureToggles` output, or globally). The product also needs the Amazon DCV component in its image. Example products such as [`examples/freertos`](../examples/freertos/product.yaml) do not enable it.
- **RDP** appears only when the `RDPConnectionOption` feature toggle is on, in the product template or globally.
- **SSH** appears only when the deployment allows it. The `SSH_CONNECTION_OPTION` setting in `config.env` controls this and defaults to `"true"`.
- **[Session Manager](#session-manager)** appears only when the `SessionManagerConnectionOption` feature toggle is on. It gives you a terminal without an SSH key.

If you see no connection option, ask your administrator which of these is set.

## DCV browser

The fastest option — no software to install.

1. Go to **My workbenches** or **My virtual targets**.
2. Select your product and choose **Log in**.
3. Choose **NICE DCV Browser** and choose **Continue**.
4. Your browser opens the DCV session directly. Log in with your credentials if prompted.

## DCV client

Better performance than the browser, especially for graphics-heavy workloads.

1. Go to **My workbenches** or **My virtual targets**.
2. Select your product and choose **Log in**.
3. Choose **NICE DCV File** and choose **Continue**.
4. If you don't have the DCV client yet, download it from the link on the page and install it.
5. Download the connection file and open it with the DCV client.
6. Log in with your credentials if prompted.

## RDP

For a Windows product, where you would rather use the Remote Desktop client you already have.

1. Go to **My workbenches** or **My virtual targets**.
2. Select your product and choose **Log in**.
3. Choose **RDP** and choose **Continue**. Tick **Extend to all monitors** first if you want the session to span them.
4. Download the connection file and open it with your Remote Desktop client. It carries the instance's address and your user name in the form `DOMAIN\USERID`, and asks for a 1920×1080 session.
5. If the product allows a password login, the page has a **Reveal password** control; use that password when the client prompts.

## SSH

For terminal-only access — useful for virtual targets and headless workloads.

1. Go to **My workbenches** or **My virtual targets**.
2. Select your product and choose **Log in**.
3. Confirm by choosing **Log in** again. VEW downloads an SSH key file named `connect_vew-pp-<UUID>.key`.
4. Lock down the key permissions so only you can read it:

   ```bash
   chmod 0600 connect_vew-pp-<UUID>.key
   ```

5. Get the public IP: go back to the product list, select your product, and choose **View details**. Copy the **Public IP** from the General configuration section.
6. Connect:

   ```bash
   ssh -i path/to/connect_vew-pp-<UUID>.key ubuntu@<public-ip>
   ```

   Replace `ubuntu` with the appropriate user if your product runs a different OS (e.g., `ec2-user` for Amazon Linux, `Administrator` for Windows via SSH).

## Session Manager

A terminal through AWS Systems Manager. It needs no SSH key and no open port, and you don't need an AWS account.

1. Install the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) and its [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html).
2. Go to **My workbenches** or **My virtual targets**.
3. Select your product and choose **Log in**.
4. Choose **Session Manager**, choose **Continue**, then choose **Copy command**.
5. Paste the command into a terminal on macOS, Linux, or WSL. Its credentials expire after an hour; get a new command after that.

The shell starts as `ssm-user`. Run `sudo -iu ubuntu`, or the product's own user, to switch.

The same credentials can carry SSH over the session, so an SSH client reaches the product with no open port: as the client's proxy command, use `aws ssm start-session --target <instance-id> --document-name AWS-StartSSHSession --parameters portNumber=22` with the credentials in its environment. They can also forward a port of the product to your machine with `AWS-StartPortForwardingSession`. They cannot forward to any other host. Session Manager logs that such a session took place, but not what passed through it, as it does for a shell; a deployment that relies on shell session logs should know that SSH and forwarded ports are not in them.

SSH over the session logs in with your own key. Before you connect, let your public key log in as `ubuntu` for five minutes:

```bash
aws ssm send-command --instance-ids <instance-id> --document-name VEW-SshPublicKey \
  --parameters publicKey="$(cut -d' ' -f1,2 ~/.ssh/id_ed25519.pub)"
```

The key is accepted for new logins until those five minutes are up; a connection already open stays up. The credentials may send this one command, and only to their own instance. It needs no SSH key from VEW, so it works with SSH turned off for the deployment. The product's own SSH key (see [SSH](#ssh)) works too, while SSH is turned on.

Administrators turn the option on in the provisioning API's feature toggles parameter, `/<prefix>-provisioning-api-<environment>/feature-toggles`, with an entry for `SessionManagerConnectionOption`. Set `enabled` to `true` for everyone, or list upper-case user IDs in `userOverrides` to try it with a few users first.
