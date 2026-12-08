# Vigia de Passagens ✈️

Vigia preços de passagens aéreas no Google Voos 24 horas por dia e avisa no **Telegram** (e na tela do computador) quando aparece uma passagem barata.

A cada checagem você recebe um resumo em blocos: uma mensagem por grupo de datas e, dentro dela, as 3 passagens mais baratas de cada origem (o preço abre o Google Voos):

```
✈️ PASSAGENS PARA RECIFE
2 adultos · econômica · só ida
🎯 Meta: R$ 900/pessoa
Toque no preço para abrir no Google Voos

🟦 10 a 12 de março
━━━━━━━━━━━━━━━━

📍 SÃO PAULO → RECIFE
🥇 R$ 742 por pessoa · R$ 1.484 para 2 ✅
      Qui 11/03 · 06:10 · direto · 3h15 · LATAM
🥈 R$ 815 por pessoa · R$ 1.630 para 2 ✅
      Qua 10/03 · 13:40 · 1 parada · 4h25 · GOL
🥉 ...

📍 CAMPINAS → RECIFE
🥇 R$ 968 por pessoa · R$ 1.936 para 2
      Sex 12/03 · 07:30 · direto · 3h15 · Azul
...

━━━━━━━━━━━━━━━━
💰 Mais barato: São Paulo · Qui 11/03
      R$ 742 por pessoa · R$ 1.484 para 2
✈️ Direto mais barato: São Paulo · Qui 11/03 06:10
      R$ 742 por pessoa · R$ 1.484 para 2
```

Rotas com as mesmas datas e o mesmo destino ficam no mesmo grupo; datas diferentes viram outra mensagem (🟦 Grupo 1, 🟩 Grupo 2…).

Quando o preço fica abaixo da sua meta ou cai de repente, chega um alerta 🚨 na hora.

## Recursos

- Várias rotas e origens ao mesmo tempo (ex.: São Paulo **ou** Campinas → Recife)
- Faixa de datas: testa cada dia e mostra o mais barato
- Só ida ou ida e volta, qualquer classe, vários passageiros
- Meta de preço e alerta de queda percentual, sem repetir o mesmo aviso
- Links que abrem o Google Voos já na busca certa
- Envio para várias pessoas no Telegram
- Roda sozinho no Mac (launchd), Linux (cron) ou Windows (Agendador de Tarefas)

## Instalação

Precisa de Python 3.10 ou mais novo.

```bash
git clone <url-deste-repositorio>
cd vigia-passagens
cp config.exemplo.json config.json   # depois edite com as suas rotas
```

Ligue o vigia (o número é o intervalo em horas):

| Sistema | Ligar | Desligar |
|---|---|---|
| Mac | `./instalar-mac.sh 3` | `./desinstalar-mac.sh` |
| Linux | `./instalar-linux.sh 3` | `crontab -l \| grep -v vigia-passagens \| crontab -` |
| Windows | `powershell -ExecutionPolicy Bypass -File .\instalar-windows.ps1 -Horas 3` | `Unregister-ScheduledTask -TaskName VigiaPassagens` |

O instalador cria o ambiente Python (`.venv`), instala as dependências e já roda a primeira checagem.

## Configuração (`config.json`)

```json
{
  "rotas": [
    {
      "nome": "São Paulo -> Recife (10 a 12/03)",
      "origem": "GRU", "cidade_origem": "São Paulo",
      "destino": "REC", "cidade_destino": "Recife",
      "ida": "2027-03-10", "ida_ate": "2027-03-12",
      "classe": "ECONOMY", "paradas": "ANY",
      "adultos": 2,
      "preco_alvo": 1800
    }
  ]
}
```

| Campo | O que é |
|---|---|
| `origem` / `destino` | Código do aeroporto (GRU, GIG, VCP, REC, BSB, LIS…) |
| `cidade_origem` / `cidade_destino` | Nome que aparece na mensagem (opcional) |
| `ida` | Data de ida `AAAA-MM-DD` |
| `ida_ate` | (opcional) Testa cada dia de `ida` até esta data |
| `volta` | (opcional) Data de volta; sem ela é só ida |
| `classe` | `ECONOMY`, `PREMIUM_ECONOMY`, `BUSINESS` ou `FIRST` |
| `paradas` | `ANY`, `NON_STOP`, `ONE_STOP` ou `TWO_STOPS` |
| `adultos` | Número de passageiros |
| `orcamento` | (opcional) Preço **total** máximo: a varredura não avisa acima dele e avisa toda passagem nova, direta ou com 1 parada, até esse valor |
| `duracao_maxima` | (opcional) Tempo máximo de viagem em minutos, nos comandos e na varredura (ex.: 630 = 10h30) |
| `preco_alvo` | Meta de preço **total** para todos os passageiros (em reais) |

Em `alertas`:

| Campo | O que é |
|---|---|
| `queda_minima_percentual` | Avisa se cair pelo menos isso desde a última checagem |
| `notificacao_mac` | Aviso na tela (funciona também no Windows e no Linux) |
| `telegram` | Configuração do bot (veja abaixo) |

## Telegram

1. No Telegram, fale com **@BotFather**, mande `/newbot` e escolha um nome.
2. Cole o token que ele mandar em `config.json` → `alertas.telegram.bot_token`.
3. Abra o seu bot e mande **/start**.
4. Rode `.venv/bin/python vigia.py --configurar-telegram`.

**Mais pessoas recebendo:** a pessoa manda /start para o bot, você roda `--pessoas` para ver o ID dela e depois `--adicionar-pessoa ID`. Só recebe quem você adicionar.

## Comandos

| Comando | O que faz |
|---|---|
| `.venv/bin/python vigia.py` | Checa todas as rotas agora |
| `... vigia.py --status` | Mostra o relatório no terminal |
| `... vigia.py --enviar-resumo` | Manda o ranking para o Telegram agora |
| `... vigia.py --teste-alerta` | Testa se as notificações chegam |
| `... vigia.py --pessoas` | Lista quem recebe e quem pediu para entrar |
| `... vigia.py --adicionar-pessoa ID` | Passa a enviar para essa pessoa |
| `... vigia.py --remover-pessoa ID` | Para de enviar para essa pessoa |

No Windows, troque `.venv/bin/python` por `.venv\Scripts\python`.

### Pedir uma busca na hora

Deixe `.venv/bin/python comandos.py ouvir` rodando e mande para o bot no Telegram:

| Mensagem | O que busca |
|---|---|
| `/rodar` | Todas as datas do `config.json` |
| `/rodar 06 07 08` ou `/rodar 06 a 08` | Só esses dias (até 7 por vez) |
| `/rodar 10/02` | Outro mês |
| `/rodar natal 07` | Só uma cidade de origem |

- **Ligar junto com o Windows:** `powershell -ExecutionPolicy Bypass -File .\instalar-comando-windows.ps1`. Ele copia o programa para `VigiaPassagens`, na sua pasta de usuário; se mudar as rotas, rode de novo. Para desligar: `Get-ScheduledTask VigiaPassagens* | Stop-ScheduledTask -PassThru | Unregister-ScheduledTask`.
- **Varredura a cada 30 minutos:** o mesmo instalador liga o `comandos.py vigiar`, que só manda mensagem quando o menor preço de um dia, ou o menor voo direto, fica abaixo do menor já visto (guardado em `data/recordes.json`), ou quando aparece passagem nova dentro do `orcamento`.
- **No Mac:** veja "Tudo no Mac", abaixo.
- **Na nuvem, com o computador desligado:** veja "Varredura na nuvem", abaixo.
- O bot só obedece quem está cadastrado no `config.json`.
- Só um programa pode ouvir o bot por vez. Para usar `--pessoas` ou `--adicionar-pessoa`, pare o `ouvir` antes e peça para a pessoa mandar /start de novo.
- Pelo terminal: `.venv/bin/python comandos.py rodar 06 07 08` (com `--enviar`, manda também no Telegram).
- Pelo Claude Code: `/rodar 06 07 08` (skill em `.claude/skills/rodar`).

O histórico de preços fica em `data/historico.json`, o relatório em `data/relatorio.txt` e o registro em `data/vigia.log`.

### Tudo no Mac

Não precisa de senha de administrador, de Git nem de Python instalado.

1. Copie o `config.json` do outro computador para a pasta **Downloads** do Mac. Ele tem o token do bot: use um pendrive ou mande só para você, e apague a cópia depois.
2. No Terminal do Mac:

   ```bash
   curl -L https://github.com/PedroAlvimm/vigia-passagens/archive/refs/heads/main.tar.gz | tar xz -C ~ && ~/vigia-passagens-main/instalar-comando-mac.sh
   ```

Isso liga a varredura de 30 em 30 minutos e o `/rodar` do Telegram. O programa fica em `~/VigiaPassagens`.

- **Um computador por vez:** desligue o outro (ou a tarefa dele), senão os avisos chegam em dobro e os dois disputam o `/rodar`. Para deixar os dois ligados, use `instalar-comando-mac.sh --so-busca` no Mac.
- **Agências:** abra a pasta `vigia-passagens-main` no app do Claude do Mac e peça "agende a skill agencias a cada 2 horas".
- **O Mac não pode dormir:** parado ele fica acordado sozinho, mas fechar a tampa faz dormir. Deixe na tomada.
- **Desligar:** `~/vigia-passagens-main/instalar-comando-mac.sh --desligar`.

### Varredura na nuvem (GitHub Actions)

O arquivo `.github/workflows/varredura.yml` roda o `comandos.py vigiar` a cada 30 minutos nos servidores do GitHub. Para ligar, guarde o seu `config.json` como o segredo `CONFIG_JSON` do repositório:

```bash
gh secret set CONFIG_JSON < config.json
```

- O repositório pode ser público: as rotas e o token ficam no segredo, o registro da execução só diz se deu certo e os recordes são guardados criptografados.
- Mudou as rotas? Grave o segredo de novo.
- `recordes_iniciais` (opcional, no `config.json`) são os recordes da primeira varredura, no formato de `data/recordes.json`.
- Para não receber avisos repetidos, desligue a do Windows: `Disable-ScheduledTask VigiaPassagensVarredura`.
- Para parar a da nuvem: `gh workflow disable varredura.yml`.
- O `/rodar` do Telegram continua precisando do computador ligado.

## Levar para outro computador

1. Desligue no computador antigo (`./desinstalar-mac.sh`) para não rodar em dois lugares.
2. Clone o repositório no novo e copie o seu `config.json` e a pasta `data/` (o histórico).
3. Rode o instalador do sistema.

## Bom saber

- O computador precisa estar ligado e com internet. No Mac e no Windows, se ele dormir, a checagem roda ao acordar.
- Não use intervalo menor que 1 hora nem faixas de datas muito longas: o Google pode bloquear temporariamente.
- Os preços vêm do Google Voos. Confirme no site da companhia antes de comprar (bagagem e taxas podem mudar o valor).
- `config.json` tem o token do seu bot e fica fora do Git (`.gitignore`). Nunca publique esse arquivo.

## Como funciona por dentro

A história do projeto, a arquitetura e os diagramas estão em [ARQUITETURA.md](ARQUITETURA.md).

## Créditos

A busca de voos usa a biblioteca [`fli`](https://pypi.org/project/flights/) e o `search_utils.py` do projeto [flightclaw/agents](https://github.com/flightclaw/agents), sob licença MIT (veja `LICENSE-flightclaw`).
