<div align="center"><a name="readme-top"></a>

<img src=".github/capa-en.png" alt="KCU PC Dashboard" width="100%">

# KCU Painel dos PCs

**The home PCs on a single page: status, screen, remote power on and shutdown.**

**English** · [Português (Portugal)](README.pt-PT.md)

[▶️ YouTube](https://www.youtube.com/@KCUuLab) · [💬 Discord](https://discord.gg/PB48nVT9Ze) · [🎬 KCU Estúdio](https://whop.com/kcu-estudio-8e1c/) · [💡 Ideas](https://github.com/orgs/KCUuLAB/discussions/categories/ideas)

[![Check](https://github.com/KCUuLAB/kcu-painel-pcs/actions/workflows/verificar.yml/badge.svg)](https://github.com/KCUuLAB/kcu-painel-pcs/actions/workflows/verificar.yml) [![][licenca]](LICENSE) [![][commit]](https://github.com/KCUuLAB/kcu-painel-pcs/commits) [![][discord]][discord-link] [![][youtube]][youtube-link] [![][instagram]][instagram-link]

</div>

<details>
<summary><kbd>Contents</kbd></summary>

- [How it works](#how-it-works)
- [What it does](#what-it-does)
- [Requirements](#requirements)
- [Install](#install)
- [Configuration](#configuration)
- [Security](#security)
- [Tests](#tests)
- [💬 Community](#-community)
- [Licence](#licence)

</details>

> **This is an idea, not a product.** It is a simple way to have every PC at home on one page. It is here for free for anyone who wants to take it and adapt it to their own setup. No support and no warranty.

A page (on a phone or on another PC) with **one card per home computer**: whether it is on, CPU, memory, disk and GPU, the screen image, and buttons to **Turn on** (Wake-on-LAN), **Shut down** or **Suspend** (with 30 s to cancel) and **Open the screen**. There is also a **General panel** for the other devices (for example the TV) and a history of the last 24 h.

## How it works

```mermaid
flowchart LR
    tel["📱 Phone or laptop<br/>(browser)"]
    vpn{{"🔐 tailscale serve<br/>(HTTPS, only your tailnet)"}}
    subgraph srv["🖥️ Server (always on)"]
        p["painel.py<br/>only listens on localhost"]
    end
    pcs["💻 Your PCs and your Mac<br/>KCU Window on each one"]
    tv["📺 TV and other devices"]
    tel --> vpn --> p
    p -- "status and screen (with key)" --> pcs
    p -- "Wake-on-LAN" --> pcs
    p -- "each device's program" --> tv
```

The dashboard runs on an **always-on server on the home network** (it is the one that sends the Wake-on-LAN packet). It only listens on `localhost`; you get in through `tailscale serve`, which only lets devices from your tailnet through. [KCU Window](https://github.com/KCUuLAB/kcu-window) runs on each PC and provides the status and the screen image.

## What it does

| Page | What |
|---|---|
| **Base panel** | Summary: how many PCs are on, disk and GPU warnings, shortcuts |
| **PCs** | One card per computer: status, CPU/RAM/disk/GPU, screen image, Turn on, Shut down, Suspend, Open screen |
| **General panel** | TV and other devices, each with its own controller in `dispositivos.py` |
| **Mac control** | The Mac's screen and mouse through the browser (the service on the Mac side is in [KCU Window, `mac/` folder](https://github.com/KCUuLAB/kcu-window/tree/main/mac)) |
| **History** | Chart of the last 24 h per PC (`historico.py`) |
| **Watchdog** | Warns if a PC goes down outside its schedule, or if the disk or the GPU pass the limit (`vigia.py`) |

<div align="right">

[![][voltar]](#readme-top)

</div>

## Requirements

- An always-on Linux server on the home network, with `python3` (standard library only) and `systemd`.
- [Tailscale](https://tailscale.com/) on the server and on the devices (to get in from outside and for `tailscale serve`).
- [KCU Window](https://github.com/KCUuLAB/kcu-window) on each Windows PC, for the status and the screen.
- Wake-on-LAN turned on in the BIOS and on the network card of each PC you want to turn on remotely.

## Install

1. Download `kcu-painel-pcs-<versão>.zip` from the [Releases](https://github.com/KCUuLAB/kcu-painel-pcs/releases) page and unzip it on the server.
2. Run the installer (it creates the `kcu-painel` user, the `/opt/kcu-painel` folder and the `systemd` service):

   ```sh
   sudo bash instalar/instalar_servidor.sh
   # to publish on the tailnet:  sudo KCU_PAINEL_SERVE=1 bash instalar/instalar_servidor.sh
   # to stop:                    sudo bash instalar/instalar_servidor.sh --desfazer
   ```

3. Edit `/opt/kcu-painel/pcs.json` and `/opt/kcu-painel/chaves.json` with your PCs (the installer creates them from the examples and never overwrites yours) and restart: `sudo systemctl restart kcu-painel`.

<div align="right">

[![][voltar]](#readme-top)

</div>

## Configuration

All the real files stay **out of Git**; in the repository there are only the `*.exemplo.json` files.

| File | What for |
|---|---|
| `pcs.json` ([example](pcs.exemplo.json)) | The PCs: `id`, `nome`, `mac` (for Wake-on-LAN), name on the tailnet, KCU Window address, schedules (`ligar_as`, `vigiar_queda`) and shortcuts |
| `chaves.json` ([example](chaves.exemplo.json)) | Each PC's KCU Window key, by `id`. It stays only on the server: the browser never sees it |
| `dispositivos.json` ([example](dispositivos.exemplo.json)) | The other devices (TV…) and the program that controls them |
| `avisos.json` ([example](avisos.exemplo.json)) | Optional: Discord webhook for the watchdog's notices |

Environment variables: `KCU_PAINEL_PASTA` (configuration folder), `KCU_PAINEL_ESTADO` (history), `KCU_PAINEL_PORTA` (3100 by default).

The TV uses the controller in the [`tv-portatil/`](tv-portatil) folder (its own dependencies in `requirements.txt`).

## Security

- The dashboard **only listens on `localhost`**. Without `tailscale serve`, nothing from outside reaches it.
- It only accepts requests with the user header set by `tailscale serve`; actions (`POST`) also need an anti-forgery token from the page and the same origin.
- The PCs' keys stay on the server, readable only by the service.
- Shutdown and suspend wait 30 s and can be cancelled.

## Tests

```sh
python -m unittest test_painel test_vigia test_historico test_dispositivos
```

<div align="right">

[![][voltar]](#readme-top)

</div>

## 💬 Community

Questions, ideas or adaptations you made: on [Discord](https://discord.gg/PB48nVT9Ze) or in [Ideas](https://github.com/orgs/KCUuLAB/discussions/categories/ideas).

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE): you can use, study, change and share this **for personal, non-commercial use**. Selling, reselling or using this in a business needs permission: talk to us on Instagram [@kcuu.lab](https://www.instagram.com/kcuu.lab).

**Brand and images:** the KCU name, the logos and the product images belong to KCU Lab, all rights reserved. The licence covers only the code and the documentation. See [MARCA.md](MARCA.md).

<div align="right">

[![][voltar]](#readme-top)

</div>

[voltar]: https://img.shields.io/badge/BACK_TO_TOP-151515?style=flat-square&labelColor=black
[discord]: https://img.shields.io/badge/Discord-community-5865F2?style=flat-square&labelColor=black&logo=discord&logoColor=white
[discord-link]: https://discord.gg/PB48nVT9Ze
[instagram]: https://img.shields.io/badge/Instagram-kcuu.lab-E4405F?style=flat-square&labelColor=black&logo=instagram&logoColor=white
[instagram-link]: https://www.instagram.com/kcuu.lab/
[youtube]: https://img.shields.io/badge/YouTube-KCU_Lab-FF0000?style=flat-square&labelColor=black&logo=youtube&logoColor=white
[youtube-link]: https://www.youtube.com/@KCUuLab
[licenca]: https://img.shields.io/badge/licence-PolyForm_NC_1.0-E2B04A?style=flat-square&labelColor=black
[commit]: https://img.shields.io/github/last-commit/KCUuLAB/kcu-painel-pcs?style=flat-square&labelColor=black&color=E2B04A&label=updated
