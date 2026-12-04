# Bonus task — Linux virtualisation with KVM

**Outcome: partially complete.** A hardware-accelerated KVM guest runs with the
specified resources and boots cleanly. SSH into it was not achieved, because
WSL2 does not attach the guest's network interface to the libvirt bridge.

Two of the three criteria are met. The third is documented below with the
evidence, rather than claimed.

## The environment, and why it shaped everything

The host is Windows 11 running Docker Desktop, which uses the WSL2 backend.
Hyper-V and KVM cannot both own the CPU's virtualisation extensions, so a
bare-metal KVM install was never an option without dismantling the Docker
setup that the other seven tasks depend on.

The way through is **nested virtualisation**: KVM inside the WSL2 Ubuntu
distro. Microsoft's WSL2 kernel supports this, which was confirmed before
anything was installed:

```
/dev/kvm       present  (crw-rw---- root:kvm)
cpu flag       svm                       AMD virtualisation, exposed to WSL2
kernel         6.18.33.2-microsoft-standard-WSL2
kvm_amd        110592  0                 module loaded
init           systemd                   so libvirt can run properly
```

Resources available to the distro: 16 CPUs, 6857 MB RAM, 953 GB disk.

## What was built

| Setting | Value | Why |
| --- | --- | --- |
| Hypervisor | KVM via QEMU 10.2.1, libvirt 12.0.0 | KVM is the kernel module; QEMU is the userspace around it |
| Guest OS | Ubuntu 24.04.5 LTS cloud image | same OS as the EC2 host, so one set of habits covers both |
| vCPUs | 2 | leaves 14 for the host and Docker |
| Memory | 2048 MB | of 6857 MB; Docker Desktop needs the rest |
| Disk | 10 GB qcow2 | thin-provisioned, 592 MB actually allocated |
| CPU model | `host-passthrough` | the guest sees the real CPU, which is what makes nesting fast |
| Network | libvirt default NAT, `192.168.122.0/24` | WSL2 cannot bridge onto the real network |
| Access | SSH key only, no password | a key of its own, not the EC2 key |

### Resource allocation is real, not nominal

```
State:          running
CPU(s):         2
Max memory:     2097152 KiB
domain type:    kvm          <- accelerated, not emulated
```

`domain type='kvm'` is the line that matters. If nested virtualisation were
unavailable libvirt would fall back to `domain type='qemu'`, which is pure
software emulation and roughly an order of magnitude slower.

### The guest boots

Captured from the serial console:

```
[    5.082924] virtio_net virtio0 enp1s0: renamed from eth0
[  OK  ] Reached target network-online.target - Network is Online.
[  OK  ] Reached target multi-user.target - Multi-User System.

Ubuntu 24.04.5 LTS ubuntu ttyS0

ubuntu login:
```

It also took a DHCP lease from libvirt's dnsmasq:

```
Expiry Time           MAC address         IP address           Hostname
2026-12-04 17:52:21   52:54:00:70:02:ee   192.168.122.164/24   ubuntu
```

### Virtualisation features used

- **libvirt storage pool** — the user account cannot write to
  `/var/lib/libvirt/images` (mode 711, root-owned), so the disk was created
  through `vol-create-as`, `vol-upload` and `vol-resize`. libvirtd runs as
  root and does the privileged work on the caller's behalf. No `sudo` anywhere
  in the build.
- **cloud-init** — `virt-install --cloud-init clouduser-ssh-key=...` builds a
  NoCloud seed ISO and attaches it for first boot, so the guest is configured
  from a stock cloud image with no manual install.
- **Group-based access** — membership of `kvm` grants `/dev/kvm`, membership
  of `libvirt` grants the `qemu:///system` socket.
- **Lifecycle** — `define`, `start`, `destroy`, `autostart`, `dumpxml`,
  `define` from edited XML.

## What did not work, and why

### SSH into the guest

The guest is unreachable from the host. The cause is on the host side:

```
virbr0   DOWN   <NO-CARRIER,BROADCAST,MULTICAST,UP>   192.168.122.1/24
vnet0    UNKNOWN                                      (the guest's tap device)
```

`virbr0` reports **NO-CARRIER** and has no interfaces enslaved to it, while
`vnet0` exists but is not attached. libvirt created both and did not join
them, which is a WSL2 kernel behaviour rather than a configuration error.

That explains the otherwise confusing symptom: DHCP worked once, early in
boot, but ping and TCP never did. DHCP reached dnsmasq while the tap was
briefly attached; everything after it needed a bridge that was no longer
carrying traffic.

Contributing factors, none of which can be changed without root:

```
bridge-nf-call-iptables    1      bridged traffic is filtered by iptables
nf_nat                     available, not loaded
nf_conntrack               available, not loaded
iptables                   not readable: "you must be root"
```

### The attempted workaround

User-mode (SLIRP) networking with a host port forward was tried, because it
needs no bridge, no DHCP server and no netfilter rules — exactly the three
things that do not work here. It was injected through libvirt's
`<qemu:commandline>` namespace, which needs no root and no extra package.

It got close. QEMU accepted the argument and the host listened:

```
hostfwd=tcp:127.0.0.1:2222-:22
LISTEN 0 1 127.0.0.1:2222 0.0.0.0:*
```

But the replacement NIC sat at a different PCI address, so the guest renamed
it `enp0s30` where cloud-init's netplan was written for `enp1s0`. With no
matching configuration the interface never came up, so there was nothing for
the forward to reach. Giving the device the original MAC address to make the
netplan match then failed at a different layer:

```
error: GDBus.Error:org.freedesktop.systemd1.JobFailed:
Start job for unit machine-qemu\x2d2\x2dclaims\x2dkvm.scope failed with 'failed'
```

At that point the work was stopped. This is the bonus task, three graded
deliverables were still unwritten, and the failures had moved from KVM itself
to successive layers of WSL2.

## Problems met along the way

**1. `qemu-kvm` has no installation candidate.** The WSL distro is Ubuntu
26.04, not the 22.04 or 24.04 that virtualisation guides assume. `qemu-kvm`
was a transitional package removed after 22.04; the real package is
`qemu-system-x86`. Checked with `apt-cache policy` rather than guessed.

**2. A corrupt download that every tool called healthy.** The first cloud
image was truncated to 240 MB of an expected 621 MB, after a `curl -C -`
resume spliced a retry onto a bad partial file. The guest booted into the
initramfs and looped:

```
BusyBox v1.36.1 ... Usage: run-init [-d CAP,CAP...] [-n] [-c CONSOLE_DEV] NEW_ROOT NEW_INIT
```

The dangerous part is what the tools said about it:

```
qemu-img info   ->  file format: qcow2, virtual size: 3.5 GiB, corrupt: false
qemu-img check  ->  "1 leaked clusters ... no harm to data"
```

Both passed a file missing two-thirds of its contents, because a qcow2 header
sits at the start of the file and looks valid regardless of what follows. Only
the published checksum caught it:

```
expected sha256: 04e8f2461a16a44e78a370284471f29616cdd9baf1893df25807b71f985b6c94
actual   sha256: 6b61da645700be7152f0bde56b781f13b48b75bf45a3d164795f543d9ccd8e07
```

The rebuild downloads with no resume and verifies the checksum **before**
using the file. A clean re-download is cheap at this size; splicing two
responses together is not worth the saving.

**3. A guest that looked broken but was not.** Two rounds were spent assuming
the VM was at fault when the console showed it booting perfectly to a login
prompt. The failure was entirely on the host network side. Reading the guest's
own console, rather than inferring from the host, is what settled it.

## How to reproduce

```bash
# in the WSL2 Ubuntu distro
virsh -c qemu:///system list --all
virsh -c qemu:///system dominfo claims-kvm
virsh -c qemu:///system domifaddr claims-kvm
virsh -c qemu:///system console claims-kvm      # Ctrl-] to leave

# lifecycle
virsh -c qemu:///system start claims-kvm
virsh -c qemu:///system suspend claims-kvm
virsh -c qemu:///system resume claims-kvm
virsh -c qemu:///system shutdown claims-kvm
virsh -c qemu:///system autostart claims-kvm
```

## What would be done differently

On a host without Hyper-V holding the virtualisation extensions, this would be
a plain libvirt install with bridged networking and would have taken a
fraction of the time. Nested KVM inside WSL2 proves the concept but inherits a
cut-down kernel: no usable bridge, no netfilter modules, no root.

If SSH access were required rather than desirable, the honest options are a
second machine, a bare-metal Linux host, or a `.metal` EC2 instance with
nested virtualisation — the last being well outside the free tier.
