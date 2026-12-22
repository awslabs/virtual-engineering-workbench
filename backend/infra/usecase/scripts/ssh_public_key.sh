# Adds the SSH public key in $1 to the calling user's authorized_keys for a few
# minutes. The VEW-SshPublicKey document (product_publishing_enablement_app_stack.py)
# runs this as the workbench's login user, so it touches nothing that user could not.
#
# The line it adds is `expiry-time="<UTC>" <type> <base64> vew-ssh-key-push`:
# sshd stops accepting the key at that time, and checks it only when a
# connection authenticates, so a session that is already open stays up. Each
# push drops the lines carrying the marker whose time has passed and leaves
# every other line as it found it.
set -eu
umask 077

key=$1
marker=vew-ssh-key-push
valid_minutes=5

dir=$(getent passwd "$(id -un)" | cut -d: -f6)/.ssh
file=$dir/authorized_keys

[ -d "$dir" ] || mkdir -m 700 "$dir"

# Pushes for the same user take turns, so neither loses the other's key.
exec 9<"$dir"
flock -w 20 9

now=$(date -u +%Y%m%d%H%M%S)
expiry=$(date -u -d "+$valid_minutes minutes" +%Y%m%d%H%M%S)

tmp=$(mktemp "$dir/.authorized_keys.XXXXXX")
trap 'rm -f "$tmp"' EXIT

if [ -f "$file" ]; then
  # A line of ours reads expiry-time="YYYYMMDDHHMMSSZ" ..., so its time is the
  # 14 characters after the 13 of `expiry-time="`.
  awk -v now="$now" -v marker="$marker" '
    $NF == marker && index($0, "expiry-time=\"") == 1 && substr($0, 28, 2) == "Z\"" && substr($0, 14, 14) < now { next }
    { print }
  ' "$file" >"$tmp"
  chmod --reference="$file" "$tmp"
fi
printf 'expiry-time="%sZ" %s %s\n' "$expiry" "$key" "$marker" >>"$tmp"
mv -f "$tmp" "$file"
trap - EXIT
echo "added until ${expiry}Z"
