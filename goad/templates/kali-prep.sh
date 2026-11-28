#!/bin/bash
# Prepares Kali's prebuilt VMware image as a goad template (goad template import kali).
# goad copies this file into the guest and runs it as kali, with that account's password as $1.
# Clones then configure themselves from guestinfo.metadata/userdata through cloud-init's VMware
# datasource, like ubuntu2404 clones (packer/ubuntu/scripts/cloud-init-reset.sh): hostname, the goad
# user's password, static IP on the lab NIC, SSH, and the guestinfo.goad.firstboot marker.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    printf '%s\n' "${1:?usage: kali-prep.sh <password of the calling user>}" | sudo -S -p '' bash "$0"
    exit 0
fi

exec > >(tee -a /var/log/goad-kali-prep.log) 2>&1
echo "kali-prep.sh started $(date -u +%FT%TZ)"

# ca_certs_dir certificates goad copied in, as packer/ubuntu/scripts/import-ca.sh does for ubuntu2404
count=0
mkdir -p /usr/local/share/ca-certificates
for cert in /tmp/goad-ca-*; do
    [ -f "$cert" ] || continue
    name=$(basename "${cert%.*}")
    if grep -q 'BEGIN CERTIFICATE' "$cert"; then
        cp "$cert" "/usr/local/share/ca-certificates/$name.crt"
    else
        openssl x509 -inform der -in "$cert" -out "/usr/local/share/ca-certificates/$name.crt"
    fi
    rm -f "$cert"
    count=$((count + 1))
done
update-ca-certificates
echo "$count certificate(s) imported"

# goad starts this script as soon as VMware Tools answers, which can be before NetworkManager has a DHCP lease
nm-online -s -q -t 180 || true
export DEBIAN_FRONTEND=noninteractive
# packagekit can hold the dpkg lock right after boot: wait for it instead of failing
for attempt in 1 2 3 4 5; do
    apt-get -o DPkg::Lock::Timeout=300 update && break
    [ "$attempt" -lt 5 ] || { echo 'apt-get update failed 5 times' >&2; exit 1; }
    sleep 15
done
apt-get -y -o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
    install cloud-init openssh-server open-vm-tools
apt-get clean

# goad's account on every Linux host: cloud-init sets its password per clone (chpasswd)
id goad >/dev/null 2>&1 || useradd -m -s /bin/bash goad
usermod -aG sudo goad
echo 'goad ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-goad
chmod 440 /etc/sudoers.d/90-goad

# Kali runs NetworkManager (no netplan): have cloud-init write and bring up NetworkManager profiles
cat > /etc/cloud/cloud.cfg.d/99-goad-vmware.cfg <<'CFG'
datasource_list: [ VMware, None ]
# Kali's 20_kali.cfg makes kali the default user with lock_passwd: True, so cloud.cfg's users: [default]
# locks kali/kali on every clone. The image already has the account: leave it alone.
users: []
# /etc/hosts still names the image's hostname (kali): sudo would warn on every clone
manage_etc_hosts: true
system_info:
  network:
    renderers: [ network-manager ]
    activators: [ network-manager ]
CFG
# profiles saved by the image would compete with cloud-init's for the NICs
rm -f /etc/NetworkManager/system-connections/*

# the cloud-init package enables its own units; Kali ships sshd disabled
systemctl enable ssh

# systemd 261 on Kali leaves the root filesystem read-only after boot (grub emits "ro", nothing remounts it):
# cloud-init and sshd host key generation then fail on clones. The last of ro/rw on the cmdline wins.
grep -q '^GRUB_CMDLINE_LINUX=.*\brw\b' /etc/default/grub || \
    sed -i -E 's/^(GRUB_CMDLINE_LINUX=")(.*)"$/\1\2 rw"/' /etc/default/grub
grep -q '^GRUB_CMDLINE_LINUX=' /etc/default/grub || echo 'GRUB_CMDLINE_LINUX="rw"' >> /etc/default/grub
update-grub
# cloud-init's generator output is not run on clones: pull cloud-init.target into boot directly
mkdir -p /etc/systemd/system/multi-user.target.wants
ln -sf /usr/lib/systemd/system/cloud-init.target /etc/systemd/system/multi-user.target.wants/cloud-init.target

truncate -s 0 /etc/machine-id
rm -f /var/lib/dbus/machine-id
rm -f /etc/ssh/ssh_host_*
cloud-init clean --logs --seed

echo "kali-prep.sh done $(date -u +%FT%TZ), powering off"
# poweroff a few seconds after this script exits, so vmrun runProgramInGuest sees exit code 0 first
systemd-run --on-active=15 /bin/systemctl poweroff
