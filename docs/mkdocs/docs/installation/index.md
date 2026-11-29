# 🚀 Installation

goad v2 runs from WSL on a Windows host with VMware Workstation. The README's
[Install section](https://github.com/a5ucanc/GOAD/tree/goad-v2#install) is the reference: what stays
manual, what setup changes, and how corporate proxies are handled.

Host requirements (manual):

- Windows with VMware Workstation 17.6 or later.
- WSL2 with Debian 13 or Ubuntu 24.04.
- About 100 GB free on the drive that holds the templates.

In WSL:

```bash
git clone https://github.com/a5ucanc/GOAD.git -b goad-v2
cd GOAD
./goad.sh --setup
./goad.sh --link
```

`./goad.sh --setup` asks for one UAC prompt (Windows side) and one sudo password (WSL side), each only
when there is work to do, and ends with `goad check`.
