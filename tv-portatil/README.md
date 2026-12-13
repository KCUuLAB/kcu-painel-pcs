# Controlador VIDAA portátil

Artefacto para revisão. Não instala nem emparelha a TV. Usa o mesmo MQTT/TLS legado e mantém `state` (predefinido), `volup`, `voldown`, `mute`, `key KEY_X` e `apps`, com a saída `rc = …`, `tópico => resposta` e `total: …` esperada pelo painel.

## Instalação futura

1. No Linux, colocar `tv_ctrl.py` e `requirements.txt` em `/opt/kcu-tv`, criar a venv com `python3 -m venv /opt/kcu-tv/.venv` e instalar as dependências já utilizadas com `/opt/kcu-tv/.venv/bin/python -m pip install -r /opt/kcu-tv/requirements.txt`. O painel já aponta para este destino. No Windows, usar uma pasta própria, `py -m venv .venv` e `.venv\Scripts\python.exe -m pip install -r requirements.txt`.
2. Preencher o JSON externo abaixo com o MAC da TV e caminhos para os ficheiros de autenticação **já provisionados**. No Linux, usar `/etc/kcu-tv/controlo.json` ou definir `KCU_TV_CONFIG` no ambiente do serviço. No Windows, definir `KCU_TV_CONFIG` no ambiente que executa o controlador. Usar um caminho absoluto para o JSON; os caminhos dentro do JSON podem ser relativos à pasta do próprio ficheiro. Restringir a leitura da configuração e dos ficheiros de autenticação à conta do serviço e ao administrador; não os pôr no repositório.

```json
{
  "mac": "02:00:00:00:00:42",
  "nome": "tv.example",
  "certificado": "cliente.crt",
  "chave": "cliente.key",
  "ficheiro_token": "credencial.txt"
}
```

O MAC e o nome acima são sintéticos. O campo `nome` é opcional: usar apenas um nome local que acompanhe o endereço atual da TV. O controlador consulta a cache de vizinhança IPv4 (`arp -a` no Windows; `ip -4 neigh show`, do `iproute2`, no Linux). Se não houver correspondência, pode resolver o nome configurado. Não varre a rede nem guarda endereços. Se a cache estiver vazia (por exemplo, após reiniciar o servidor), o nome resolúvel é necessário até haver entrada na cache. Se houver entre dois e quatro endereços em cache para o mesmo MAC, testa apenas a porta MQTT nesses endereços, sem enviar credenciais; só avança se exatamente um responder. Acima desse limite a descoberta falha por ambiguidade.

O TLS mantém a compatibilidade legado: não valida a identidade do servidor MQTT. Usar apenas numa rede local de confiança. A publicação MQTT não confirma que a TV executou a ação.

O botão **Ligar** só fica ativo após uma leitura recente que indique «Desligada» (inclui TV em espera ou sem resposta na rede). Usa `wake`, que envia um sinal Wake-on-LAN por broadcast local usando apenas o `mac` da configuração externa; não precisa do MQTT nem confirma que a TV ligou. Na TV, se o modelo oferecer a opção, ativar Wake-on-LAN (cabo) ou Wake-on-Wireless-Network (Wi-Fi). O controlador tem de estar numa rede local cujo broadcast chegue à TV. O suporte e a opção da TV da sala ainda não foram verificados; sem suporte, usar o comando da TV.

## Testes sintéticos

Na raiz do repositório, com as dependências já disponíveis no Python em uso:

```text
python -B -m unittest discover -s tv-portatil -v
python -B -m unittest test_dispositivos
```

Os testes simulam a vizinhança Windows/Linux, DNS, MQTT e o broadcast de `wake`, e passam a saída de estado pelo parser do painel. Não leem ficheiros de autenticação nem contactam a TV.