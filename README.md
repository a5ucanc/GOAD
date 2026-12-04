# goad-v2

goad deploys and maintains **one Active Directory lab on VMware Workstation**. Packer builds the VM
templates, goad clones them, and Ansible configures the lab. The lab is managed as one unit: it
deploys, snapshots, resets and is destroyed as a whole. You can always reset it to a clean base after
adding components or tweaking configuration, without redeploying.

> [!CAUTION]
> Lab VMs are meant for security practice. Do not expose them to the internet.

This branch (`goad-v2`) is a rewrite. The original multi-provider GOAD lives on `main`.

## Status

| Part | State |
|------|-------|
| Host checks, VM templates (`goad check`, `goad template ...`) | available |
| Labs `1domain` (dc01, srv02), `2domains`, `2forests` (`goad lab ...`, `goad snapshot ...`) | available |
| Release gate (2domains) | accepted 2026-11-23 with one deploy 40 s over the limit, see docs/release-gate/ |
| Scenarios (57, one YAML file each in `scenarios/`; 5 need an extension) | available |
| Extensions | available |
| Interactive shell (`goad` with no arguments) | available |

## Host requirements

These stay manual:

- Windows with VMware Workstation 17.6 or later (26.x tested).
- WSL2 with Debian 13 or Ubuntu 24.04 (goad needs Python 3.11 or later; Ubuntu 22.04 has 3.10).
- About 100 GB free on the drive that holds the templates.

## Install

In WSL:

```bash
git clone https://github.com/a5ucanc/GOAD.git -b goad-v2
cd GOAD
./goad.sh --setup     # one UAC prompt and one sudo prompt, each only when there is work to do
./goad.sh --link      # optional: run it as `goad` from anywhere
```

`--setup` ends with `goad check`. It is safe to re-run: steps that are already done are skipped. Re-run it
after pulling a new version, to pick up new dependencies.

What setup changes:

- Windows (elevated, `setup.ps1`): installs Packer and 7-Zip with winget; creates the host-only network
  `VMnet2` (`192.168.56.0/24`, no DHCP) unless it exists; switches `networkingMode=mirrored` to `nat` in
  `%USERPROFILE%\.wslconfig` (mirrored mode hides the VMware host-only adapters; a `.wslconfig.bak` is
  kept, and you run `wsl --shutdown` afterwards); exports the root CA of an intercepting proxy to
  `C:\goad\certs`.
- WSL (sudo): installs `python3-venv`, `sshpass`, `ca-certificates` and `openssl` when missing, and trusts
  the proxy's root CA.
- The venv at `~/.goad/v2` with goad and the Ansible collections, and `ca_certs_dir` in
  `~/.goad/config.yml` when a CA was exported.

An existing `VMnet2` on another subnet is never changed: setup stops and tells you. Existing keys in
`~/.goad/config.yml` are never changed either.

**Corporate proxies.** Networks that re-sign HTTPS (Cato, Zscaler and similar) break pip, Ansible Galaxy
and downloads inside the lab VMs unless their root CA is trusted. Setup checks a few download hosts from
WSL; when their certificates do not verify against the public roots, it takes the proxy's root from the
Windows certificate store, trusts it in WSL, and points `ca_certs_dir` at it so every template trusts it
too. Nothing is vendor-specific. If you change networks, re-run `./goad.sh --setup`.

Logs of the Windows side: `C:\goad\setup\check.log` and `C:\goad\setup\setup.log`.

## Configuration

Optional: `~/.goad/config.yml`. Every key has a default:

```yaml
template_root: C:\goad\templates     # versioned templates
lab_root: C:\goad\lab                # lab VMs
vmware_dir: C:\Program Files (x86)\VMware\VMware Workstation
packer: packer.exe                   # or a full path
vmnet: VMnet2
ip_range: 192.168.56
ca_certs_dir: C:\goad\certs          # see below; unset by default
isos:                                # override an ISO source per OS
  win2025:
    url: D:\iso\win2025.iso
    checksum: none                   # or sha256:<hex>
```

Default ISOs are the Microsoft evaluation images (Server 2022, Server 2025, Windows 11 Enterprise) and
Ubuntu 24.04 live server.

### Networks with TLS interception

If your network intercepts TLS (a corporate proxy with its own root CA), export that root certificate
into a folder and set `ca_certs_dir`. Every `.cer` / `.crt` file in it is trusted by every template.

## Interactive shell

Run `goad` with no arguments in a terminal to open the `goad>` prompt:

```
$ goad
goad 2.0.0. Tab completes, help lists commands, Ctrl-D quits.
goad> scenario enable esc1 --target dc01
goad> creds
```

- Tab completes commands, options and real values: scenarios and their valid targets, extensions that
  apply (for `add`) or are installed (for `remove`), VMs, snapshots and templates. Each shows its help.
- `help` lists the commands; `help <command>` prints that command's `-h`.
- The `lab` actions work without `lab`: `start`, `status`, `tree`, `creds`, `reset`, ...
  (only inside the shell; on the command line it stays `goad lab creds`).
- History is kept in `~/.goad/history`; the grey hint completes a line from it (Right arrow accepts).
- The bottom bar shows the lab, how many of its VMs run, and the current snapshot. It refreshes after each
  command.
- Each command runs as its own `goad` process: Ctrl-C stops that command and returns to the prompt.
  `exit`, `quit` or Ctrl-D leave the shell.

After upgrading an existing install, re-run `./goad.sh --setup`.

## Templates

```bash
goad template build win2025      # win2022 | win2025 | win11 | ubuntu2404
goad template import kali        # Kali's prebuilt VMware image (needs 7-Zip: winget install 7zip.7zip)
goad template list
goad template test win2025       # clone, first boot, readiness check, delete
goad template delete win2025-v1  # --yes to skip the prompt
```

- Each build is a new version (`win2025-v1`, `win2025-v2`, ...) under `template_root`. It is immutable,
  and it ends on a powered-off snapshot named `base`.
- Windows templates are patched, have VMware Tools, PSRP enabled, and are sysprepped. Server templates
  also have AD DS, DNS and the RSAT tools (AD, DNS, AD CS) installed but not configured. The AD CS role
  itself is installed by provisioning, on CA hosts only.
- Windows 11 is installed without the TPM / Secure Boot checks and without a vTPM, so it can be
  linked-cloned.
- A template that the deployed lab uses cannot be deleted.
- Build logs go to `~/.goad/logs/`.

## Labs

```bash
goad lab deploy 2domains         # 1domain | 2domains | 2forests; --range 192.168.57 to move the network
goad lab status
goad lab tree                    # forests, domains and hosts with hostnames and IPs
goad snapshot take pre-adcs      # briefly powers the lab off
goad snapshot list
goad lab reset [snapshot]        # default: base
goad lab destroy                 # --yes to skip the prompt
goad lab creds                   # domain and local Administrators, lab users, LAPS, scenario and extension accounts
goad vm stop dc01                # also: vm start, vm console; --hard on stop
```

- `deploy` clones the templates, configures network and hostnames, and boots every VM. It is resumable:
  run it again after a failure and it continues at the failed step. It prints a duration table at the end.
- The working copy of the lab definition is `~/.goad/lab.yml`. `lab.json` next to it records the deploy
  state.
- A snapshot covers every VM and a copy of `lab.yml`. `base` is taken at the end of deploy and cannot
  be deleted. `lab reset` reverts all VMs and restores `lab.yml` from the snapshot; later snapshots are kept.
- `lab start` and `lab stop` act on the whole lab. `lab provision [--tags a,b]` runs `ansible/site.yml`
  and fails if it does not exist yet.
- `lab destroy` deletes the VMs, their folders and the state.

Example:

```bash
goad lab deploy 1domain
goad snapshot take before-change
goad lab reset before-change     # prints: lab reset to before-change in 94s
goad lab destroy --yes
```

## Scenarios

A scenario is one vulnerability or misconfiguration (kerberoast, ESC8, rbcd, ...) described by one YAML
file in `scenarios/`. You turn them on and off on a running lab.

```bash
goad scenario list                                  # name, group, kind, description, valid targets, where enabled
goad scenario enable kerberoast                     # --target dc01 to pick a host; default: first valid target
goad scenario enable --group adcs                   # every scenario of one group, each on its default target
goad scenario enable --all                          # every scenario the lab can take
goad scenario disable kerberoast --target dc01      # --target needed if enabled on several hosts; --yes skips the prompt
goad scenario disable --group adcs                  # every enabled scenario of a group; --all for all of them
```

- The list of enabled scenarios lives in the `scenarios:` key of `~/.goad/lab.yml`, as mappings, e.g. `scenarios: [{name: kerberoast, target: dc01}]`. `goad snapshot list` shows them as `name@target`.
- `enable` appends the entry to the working `lab.yml` and provisions with tags `content,local_groups,settings,services`.
  It takes no snapshot. Run `goad snapshot take [label]` first if you want a fixed point to return to.
  If provisioning fails, the entry stays; run `goad lab provision` again or disable the scenario.
- `enable --group` and `--all` add every scenario they can, then provision once. They skip, and print why,
  scenarios already enabled, without a valid target, missing their extension or conflicting with one added
  before. Groups: `acl`, `adcs`, `delegation`, `domain`, `host`, `kerberos`, `mssql`, `network`, `trust`
  (the `group:` key of each scenario file).
- `disable` removes the entry, resets the lab to the newest snapshot whose content is contained in the new
  `lab.yml`, then replays the remaining scenarios. It refuses, before touching any VM, if you deleted lab
  content from `lab.yml` since `base`.
- `disable --group` and `--all` remove every matching entry, on all its targets, then reset and replay once.
- A snapshot's `lab.yml` is expanded with the current scenario files, so editing a scenario file can change
  which snapshot `disable` picks.
- `goad snapshot list` has a Scenarios column. `goad lab creds` also lists scenario users.
- Coercion scenarios that Server 2025 blocks (`printerbug`, `ntlm-downgrade`) set `os: win2022` in their file and
  only target win2022 DCs. One DC per lab runs win2022 for them: dc01 on 1domain, dc02 on 2domains and 2forests.
  That DC also answers PetitPotam and DFSCoerce, which Server 2025 blocks.
- Five scenarios need an extension (`goad scenario list` says which): `mssql-sysadmin`, `mssql-impersonate-login`,
  `mssql-impersonate-user` (extension `mssql`; srv02, or `--target srv03` on 2forests), `mssql-linked` (`mssql`,
  2forests only: links srv02 to srv03) and `iis-upload` (extension `iis`). `enable` refuses until the
  extension is installed.

## Extensions

An extension adds VMs and services to a lab (one YAML file each in `extensions/`). You add and remove them
on a running lab.

```bash
goad extension list                  # name, description, applies to this lab, installed
goad extension add elk               # add to lab.yml, create the VMs, provision, snapshot ext-elk
goad extension remove elk            # --yes skips the prompt
```

- The installed list lives in the `extensions:` key of `~/.goad/lab.yml`. `goad lab creds` lists extension accounts; `goad snapshot list` has an Extensions column.
- A snapshot taken with a different extension list than the current `lab.yml` is unusable: `goad lab reset` refuses it, and `goad snapshot list` marks it `(unusable)`.
- `add` is resumable: if it fails, run the same command again. Another extension cannot be added while one is half added.
- `remove` works newest first: remove the last extension added before an older one. It refuses while scenarios depend on the extension, deletes only the VMs it brought, resets to the newest snapshot without it and replays the remaining scenarios.

## Provisioning

`deploy` runs `ansible/site.yml` as its `provision` step. `goad lab provision` runs it again on the
deployed lab. Plays run in this order:

| Play | Hosts | Tags | Roles |
|---|---|---|---|
| common | all Windows hosts | `common` | connect (members, runs with every tag), common |
| forest | forest root DCs | `forest` | forest |
| child | child DCs | `child` | child_domain |
| trust | DCs | `trust` | dc_dns records cleanup, trust |
| join and content | DCs and members | `join`, `content`, `adcs` | join (members), ca_feature (starts the AD CS role install on CA hosts), ad_content (DCs) |
| foreign members | DCs | `content` | foreign_members (cross-forest group members) |
| post-join | all Windows hosts | `laps`, `local_groups` | laps_schema, laps_dc, local_groups, laps_host |
| settings | all Windows hosts | `settings`, `adcs` | adcs (CA hosts: waits for the AD CS role install, then the CA), settings (the lab.yml `settings` catalogue) |
| services | all Windows hosts | `services` | mssql, iis, exchange (hosts whose `services` lists them: extensions and their scenarios) |
| linux | Linux hosts (extensions) | `linux` | linux_join (hosts with a domain), elk, wazuh_manager (hosts whose `services` lists them) |
| agents | all Windows hosts | `agents` | elk_agent, wazuh_agent (when the elk or wazuh extension is installed) |

```bash
goad lab provision                       # every play
goad lab provision --tags content        # OUs, users, groups and foreign members (and the join play)
goad lab provision --tags settings       # re-apply security settings after editing lab.yml
goad lab provision --tags laps,adcs      # a tag selects whole plays; the connect role always runs
```

- Provisioning is additive: edit `~/.goad/lab.yml` (users, groups, settings) and run `goad lab provision`.
  Removing a user or group from `lab.yml` does not delete it from AD: `goad lab reset` is the way back
  to a clean state. Adding, removing or renaming hosts, or changing their OS or address, needs a
  destroy and redeploy.
- A second run on an unchanged lab reports `changed=0` on every host.
- `goad scenario enable` and `disable` replay only the `content`, `local_groups`, `settings` and `services`
  tags. The `linux` and `agents` plays are outside that set: scenarios never change them. The `services`
  replay is idempotent, but slower when the exchange extension is installed (the exchange role checks
  its whole setup again).
- Each run writes `~/.goad/logs/provision-<date>.log`. It ends with the `PLAY RECAP` and a per-role
  duration table (the `profile_roles` callback), for example `forest ---- 1280.16s` on a fresh 2forests deploy.
- On a terminal, provisioning shows a live view: the current play and task, a per-host ok/changed count,
  and the failed tasks with their messages at the end. The full Ansible output goes only to the log.
  `goad --verbose lab provision` (or `GOAD_VERBOSE=1`) shows the raw Ansible output instead.
  Output that is not a terminal always gets the raw output.
- Hosts with `laps: true` get native Windows LAPS. `goad lab creds` reads the current password from the
  domain controller with `Get-LapsADPassword` and shows it in the `local <host> (LAPS)` row. When the
  DC cannot be reached, the row says `unavailable: ...`.

## Agent bridge (MCP)

`goad mcp` serves the deployed lab to an agent over MCP on stdio, or over HTTP with `--listen`. It is meant for an agent that runs
tests against the lab and puts it back afterwards.

1. Enable the scenarios you want: `goad scenario enable ...`.
2. Take the snapshot the agent will return to: `goad snapshot take <label>`. It becomes the current
   snapshot.
3. Register the server with the agent, for Claude Code:

   ```bash
   claude mcp add goad -- /mnt/c/Labs/GOAD/goad.sh mcp
   ```

   Run `./goad.sh --setup` first: a first-run setup started through `goad.sh mcp` would print to stdout
   and break the protocol.

Tools:

- `lab_vms`: host, hostname, IP, template and power state of each VM, and the current snapshot.
- `lab_architecture`: forests, trusts, domains, and each host's IP, role, OS, features, services and
  enabled scenarios.
- `lab_creds`: the same accounts and passwords as `goad lab creds`, LAPS included.
- `lab_reset`: resets every VM and `lab.yml` to the current snapshot and waits until the lab is ready.
  It takes no arguments: the agent cannot reset to any other snapshot. With no current snapshot it fails
  and changes nothing. A second `lab_reset` while one runs is refused. A reset takes minutes: give the
  client a tool timeout longer than that (Claude Code: `MCP_TOOL_TIMEOUT`, in milliseconds).

`lab_creds` hands the lab passwords to the agent, and so to its model provider.

### From another machine

`goad mcp --listen HOST:PORT` serves the same tools over streamable HTTP at `http://HOST:PORT/mcp`.
Every request must carry `Authorization: Bearer <token>`; others get 401. The token comes from
`$GOAD_MCP_TOKEN`, else from `~/.goad/mcp-token`, which the first run creates (mode 600).

WSL must stay in NAT networking: mirrored mode does not mirror the VMware host-only adapters, so WSL
loses its route to the lab. Under NAT, Windows forwards its own `127.0.0.1` to WSL; a portproxy on
Windows takes the port from the network to that forwarded loopback. Use a different port on each side,
so the portproxy and WSL's loopback forwarding do not fight over one port.

```bash
./goad.sh mcp --listen 0.0.0.0:18765                    # in WSL, on the lab host
```

Once, from an elevated PowerShell on the host:

```powershell
netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=8765 connectaddress=127.0.0.1 connectport=18765
New-NetFirewallRule -DisplayName "goad mcp" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow
```

On the client, with the token from `~/.goad/mcp-token` copied over:

```bash
claude mcp add --transport http goad http://<lab-host>:8765/mcp --header "Authorization: Bearer <token>"
```

A VM on the lab host itself reaches the server at the host's address on its VMware network, such as
`192.168.83.1` on VMnet8.

The transport is plain HTTP: the token and the lab passwords from `lab_creds` cross the network
unencrypted. Use it on a trusted network, add `-RemoteAddress <client>` to the firewall rules, or tunnel
it over SSH (`ssh -L 8765:127.0.0.1:18765 ...` with `--listen 127.0.0.1:18765` and no portproxy).

## Commands and scripts

Every command works without a terminal. A prompt that cannot be answered fails with exit code 2 and
asks for `--yes`. Errors exit 1.

## Release gate

The core counts as done when one run of the gate on `2domains` passes all four limits. Each limit is
strict: a sample equal to the limit fails.

| Check | Limit | Count |
|---|---|---|
| Whole-lab snapshot | under 120 s | 3 |
| Reset to `base`, until every host answers | under 300 s | 5 in a row |
| Deploy from already-built templates | under 2100 s | 3 in a row |
| `goad template test` for `win2022`, `win2025`, `win11`, `ubuntu2404` | passes | 1 each |

Every command must succeed on its first call: a deploy that needs a resume fails the gate.

Run it by hand on the VMware host with all four templates built, 16 GB of free RAM and no lab
deployed:

```
pytest -m live -k gate -s
```

It takes 2 to 4 hours and writes a timed report to `~/.goad/logs/release-gate-<YYYYmmdd-HHMMSS>.md`.
Committed reports are in `docs/release-gate/`.

The 2026-11-22 run failed by one sample: the first deploy took 2140 s, the other two 1917 s and
1900 s. The maintainer accepted that result on 2026-11-23. Scenario and extension porting starts
only after an accepted gate run.

## Development

```bash
~/.goad/v2/bin/pip install -r requirements-dev.txt
~/.goad/v2/bin/pytest            # unit tests
~/.goad/v2/bin/pytest -m live    # on the VMware host: real builds and template tests
```
