<div align="center"><a name="readme-top"></a>

<img src=".github/capa.png" alt="KCU Painel dos PCs" width="100%">

# KCU Painel dos PCs

**Os PCs da casa numa só página: estado, ecrã, ligar à distância e desligar.**

[▶️ YouTube](https://www.youtube.com/@KCUuLab) · [💬 Discord](https://discord.gg/PB48nVT9Ze) · [🎬 KCU Estúdio](https://whop.com/kcu-estudio-8e1c/) · [💡 Ideias](https://github.com/orgs/KCUuLAB/discussions/categories/ideas)

[![Verificar](https://github.com/KCUuLAB/kcu-painel-pcs/actions/workflows/verificar.yml/badge.svg)](https://github.com/KCUuLAB/kcu-painel-pcs/actions/workflows/verificar.yml) [![][licenca]](LICENSE) [![][commit]](https://github.com/KCUuLAB/kcu-painel-pcs/commits) [![][discord]][discord-link] [![][youtube]][youtube-link] [![][instagram]][instagram-link]

</div>

<details>
<summary><kbd>Índice</kbd></summary>

- [Como funciona](#como-funciona)
- [O que faz](#o-que-faz)
- [Requisitos](#requisitos)
- [Instalar](#instalar)
- [Configuração](#configuração)
- [Segurança](#segurança)
- [Testes](#testes)
- [💬 Comunidade](#-comunidade)
- [Licença](#licença)

</details>

> **Isto é uma ideia, não um produto.** É a forma como nós fazemos isto em casa. Está aqui de graça para quem quiser pegar e adaptar ao seu. Sem suporte e sem garantias.
>
> *This is an idea, not a product: how we do it at home, free for anyone to take and adapt. No support, no warranty.*

Uma página (no telemóvel ou noutro PC) com **um cartão por computador da casa**: se está ligado, CPU, memória, disco e GPU, a imagem do ecrã, e botões para **Ligar** (Wake-on-LAN), **Desligar** ou **Suspender** (com 30 s para cancelar) e **Abrir o ecrã**. Há ainda um **Painel geral** para os outros aparelhos (por exemplo a TV) e um histórico das últimas 24 h.

*A single page with one card per home computer: status, screen preview, Wake-on-LAN, shutdown with a 30 s undo, plus other devices such as the TV. (Interface in Portuguese.)*

## Como funciona

```mermaid
flowchart LR
    tel["📱 Telemóvel ou portátil<br/>(browser)"]
    vpn{{"🔐 tailscale serve<br/>(HTTPS, só a tua tailnet)"}}
    subgraph srv["🖥️ Servidor (sempre ligado)"]
        p["painel.py<br/>só escuta em localhost"]
    end
    pcs["💻 PC de trabalho · PC de jogos · Mac<br/>KCU Window em cada um"]
    tv["📺 TV e outros aparelhos"]
    tel --> vpn --> p
    p -- "estado e ecrã (com chave)" --> pcs
    p -- "Wake-on-LAN" --> pcs
    p -- "programa de cada aparelho" --> tv
```

O painel corre num **servidor sempre ligado na rede de casa** (é ele que manda o pacote Wake-on-LAN). Só escuta em `localhost`; entra-se pelo `tailscale serve`, que só deixa passar aparelhos da tua tailnet. Em cada PC corre o [KCU Window](https://github.com/KCUuLAB/kcu-window), que dá o estado e a imagem do ecrã.

## O que faz

| Página | O quê |
|---|---|
| **Painel base** | Resumo: quantos PCs ligados, avisos de disco e GPU, atalhos |
| **PCs** | Um cartão por computador: estado, CPU/RAM/disco/GPU, imagem do ecrã, Ligar, Desligar, Suspender, Abrir ecrã |
| **Painel geral** | TV e outros aparelhos, cada um com o seu controlador em `dispositivos.py` |
| **Controlo do Mac** | Ecrã e rato do Mac pelo browser (o serviço do lado do Mac está no [KCU Window, pasta `mac/`](https://github.com/KCUuLAB/kcu-window/tree/main/mac)) |
| **Histórico** | Gráfico das últimas 24 h por PC (`historico.py`) |
| **Vigia** | Avisa se um PC cai fora do horário, ou se o disco ou a GPU passam do limite (`vigia.py`) |

<div align="right">

[![][voltar]](#readme-top)

</div>

## Requisitos

- Um servidor Linux sempre ligado na rede de casa, com `python3` (só biblioteca padrão) e `systemd`.
- [Tailscale](https://tailscale.com/) no servidor e nos aparelhos (para entrar de fora e para o `tailscale serve`).
- [KCU Window](https://github.com/KCUuLAB/kcu-window) em cada PC Windows, para o estado e o ecrã.
- Wake-on-LAN ligado na BIOS e na placa de rede de cada PC que queiras ligar à distância.

## Instalar

1. Descarrega o `kcu-painel-pcs-<versão>.zip` da página de [Releases](https://github.com/KCUuLAB/kcu-painel-pcs/releases) e descompacta-o no servidor.
2. Corre o instalador (cria o utilizador `kcu-painel`, a pasta `/opt/kcu-painel` e o serviço `systemd`):

   ```sh
   sudo bash instalar/instalar_servidor.sh
   # para publicar na tailnet:   sudo KCU_PAINEL_SERVE=1 bash instalar/instalar_servidor.sh
   # para parar:                 sudo bash instalar/instalar_servidor.sh --desfazer
   ```

3. Edita `/opt/kcu-painel/pcs.json` e `/opt/kcu-painel/chaves.json` com os teus PCs (o instalador cria-os a partir dos exemplos e nunca escreve por cima dos teus) e reinicia: `sudo systemctl restart kcu-painel`.

<div align="right">

[![][voltar]](#readme-top)

</div>

## Configuração

Todos os ficheiros reais ficam **fora do Git**; no repositório só há os `*.exemplo.json`.

| Ficheiro | Para quê |
|---|---|
| `pcs.json` ([exemplo](pcs.exemplo.json)) | Os PCs: `id`, `nome`, `mac` (para o Wake-on-LAN), nome na tailnet, endereço do KCU Window, horários (`ligar_as`, `vigiar_queda`) e atalhos |
| `chaves.json` ([exemplo](chaves.exemplo.json)) | A chave do KCU Window de cada PC, por `id`. Fica só no servidor: o browser nunca a vê |
| `dispositivos.json` ([exemplo](dispositivos.exemplo.json)) | Os outros aparelhos (TV…) e o programa que os controla |
| `avisos.json` ([exemplo](avisos.exemplo.json)) | Opcional: webhook do Discord para os avisos do vigia |

Variáveis de ambiente: `KCU_PAINEL_PASTA` (pasta da configuração), `KCU_PAINEL_ESTADO` (histórico), `KCU_PAINEL_PORTA` (por omissão 3100).

A TV usa o controlador da pasta [`tv-portatil/`](tv-portatil) (dependências próprias em `requirements.txt`).

## Segurança

- O painel **só escuta em `localhost`**. Sem `tailscale serve`, nada de fora lhe chega.
- Só aceita pedidos com o cabeçalho de utilizador posto pelo `tailscale serve`; as ações (`POST`) exigem ainda um token anti-falsificação da página e a mesma origem.
- As chaves dos PCs ficam no servidor, legíveis só pelo serviço.
- Desligar e suspender esperam 30 s e podem ser canceladas.

## Testes

```sh
python -m unittest test_painel test_vigia test_historico test_dispositivos
```

<div align="right">

[![][voltar]](#readme-top)

</div>

## 💬 Comunidade

Dúvidas, ideias ou adaptações que fizeste: no [Discord](https://discord.gg/PB48nVT9Ze) ou nas [Ideias](https://github.com/orgs/KCUuLAB/discussions/categories/ideas).

## Licença

[PolyForm Noncommercial 1.0.0](LICENSE): podes usar, estudar, alterar e partilhar **para uso pessoal e sem fins comerciais**. Vender, revender ou usar isto num negócio precisa de autorização: fala connosco no Instagram [@kcuu.lab](https://www.instagram.com/kcuu.lab).

*Free for personal, noncommercial use. Selling or commercial use requires permission from KCU Lab.*

**Marca e imagens:** o nome KCU, os logótipos e as imagens dos produtos são do KCU Lab, com todos os direitos reservados. A licença cobre só o código e a documentação. Ver [MARCA.md](MARCA.md).

<div align="right">

[![][voltar]](#readme-top)

</div>

[voltar]: https://img.shields.io/badge/VOLTAR_AO_TOPO-151515?style=flat-square&labelColor=black
[discord]: https://img.shields.io/badge/Discord-comunidade-5865F2?style=flat-square&labelColor=black&logo=discord&logoColor=white
[discord-link]: https://discord.gg/PB48nVT9Ze
[instagram]: https://img.shields.io/badge/Instagram-kcuu.lab-E4405F?style=flat-square&labelColor=black&logo=instagram&logoColor=white
[instagram-link]: https://www.instagram.com/kcuu.lab/
[youtube]: https://img.shields.io/badge/YouTube-KCU_Lab-FF0000?style=flat-square&labelColor=black&logo=youtube&logoColor=white
[youtube-link]: https://www.youtube.com/@KCUuLab
[licenca]: https://img.shields.io/badge/licença-PolyForm_NC_1.0-E2B04A?style=flat-square&labelColor=black
[commit]: https://img.shields.io/github/last-commit/KCUuLAB/kcu-painel-pcs?style=flat-square&labelColor=black&color=E2B04A&label=atualizado
