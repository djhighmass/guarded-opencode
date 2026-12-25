# Running the checks in a throwaway VM

`guarded check`, plugin installs and sandbox tests run a real OpenCode. CI does not run them, so before changing the rules or the launcher, run them on a machine where
nothing matters. These steps make an Ubuntu 24.04 VM on a Linux x86_64 host with KVM.

## Make the VM
On the host (`sudo apt install qemu-system-x86 qemu-utils genisoimage`; your user needs access to `/dev/kvm`):
```sh
mkdir -p ~/guarded-vm && cd ~/guarded-vm
base=https://cloud-images.ubuntu.com/releases/noble/release
img=ubuntu-24.04-server-cloudimg-amd64.img
curl -fLO "$base/$img"
curl -fLO "$base/SHA256SUMS"
grep "$img\$" SHA256SUMS | sha256sum -c
```
Go on only if that says `OK`; if it does not, delete the image and download it again.
```sh
ssh-keygen -q -t ed25519 -N '' -f vmkey
cat > user-data <<EOF
#cloud-config
users:
  - name: tester
    shell: /bin/bash
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys:
      - $(cat vmkey.pub)
package_update: true
packages: [curl, git, bubblewrap, python3]
ssh_pwauth: false
EOF
printf 'instance-id: guarded-vm-1\nlocal-hostname: guarded-vm\n' > meta-data
genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data
qemu-img create -q -f qcow2 -b "$img" -F qcow2 disk.qcow2 20G

qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 2 -m 4096 -display none -daemonize -pidfile qemu.pid \
  -drive file=disk.qcow2,if=virtio -drive file=seed.iso,if=virtio,format=raw,media=cdrom \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device virtio-net-pci,netdev=n0
```
The VM's SSH port is reachable from the host only. The host key check is off below because every new VM has a new key:
```sh
vm() { ssh -i ~/guarded-vm/vmkey -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR tester@127.0.0.1 "$@"; }
until vm true 2>/dev/null; do sleep 5; done
vm cloud-init status --wait
```

## Run the checks
From your checkout on the host, copy the code in (uncommitted changes included), install OpenCode 2 and run (the commands are chained, so a failed step stops the rest):
```sh
cd ~/guarded-opencode &&     # your checkout, wherever it is
(set -o pipefail; tar cz --exclude=./.git --exclude=./state . | vm 'rm -rf g && mkdir g && tar xz -C g') &&
vm 'set -o pipefail; curl -fsSL https://opencode.ai/v2/install | bash' &&
vm 'export PATH=$HOME/.opencode/bin:$PATH; opencode --version; cd g && ./guarded check' &&
vm 'cd g && for t in launcher update plugin; do python3 -I checks/${t}_test.py || exit 1; done'
```
`guarded check` should end with three `PASS` lines. Note the OpenCode version it ran on when you report a result.

## Sandbox check
Ubuntu 24.04 blocks `bwrap` until you do the steps in [Ubuntu 24.04 AppArmor](../README.md#ubuntu-2404-apparmor), inside the VM, but leave out their last line
(`guarded check --sandbox`): the plugin is not installed yet, and the commands below run that check. The plugin install asks before downloading:
```sh
vm -t 'cd g && ./guarded plugin sandbox-mode'
vm 'export PATH=$HOME/.opencode/bin:$PATH; cd g && ./guarded check --sandbox'
```

## Stop or remove
```sh
vm 'sudo poweroff'
rm -rf ~/guarded-vm     # only when you no longer want this VM
```
To start it again, run the `qemu-system-x86_64` command from `~/guarded-vm`. If a check was interrupted and the next one says a port is in use, run `vm 'pkill -f "opencode serve"'`.
