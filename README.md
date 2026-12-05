# Vigia de Passagens ✈️

Vigia preços de passagens aéreas no Google Voos 24 horas por dia e avisa no **Telegram** (e na tela do computador) quando aparece uma passagem barata.

A cada checagem você recebe um ranking curto com as 3 passagens mais baratas:

```
✈️ Top 3 passagens · 2 adultos
🎯 Meta: R$ 900/pessoa

🥇 R$ 742/pessoa ✅
São Paulo → Recife · Qui 11/03
06:10 → 09:25 · direto · LATAM
Ver no Google Voos

🥈 R$ 815/pessoa ✅
São Paulo → Recife · Qua 10/03
13:40 → 18:05 · 1 parada · GOL
Ver no Google Voos

🥉 R$ 968/pessoa
Campinas → Recife · Sex 12/03
07:30 → 10:45 · direto · Azul
Ver no Google Voos
```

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

O histórico de preços fica em `data/historico.json`, o relatório em `data/relatorio.txt` e o registro em `data/vigia.log`.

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
