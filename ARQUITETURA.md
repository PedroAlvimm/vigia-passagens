# Como o Vigia de Passagens funciona

Este documento conta como o projeto foi feito e mostra a arquitetura: as peças, como elas conversam e o que acontece em cada checagem. Para instalar e usar, veja o [README](README.md).

## Em uma frase

Um script Python que o próprio sistema operacional roda de tempos em tempos. A cada rodada ele pesquisa as rotas configuradas no Google Voos, guarda o histórico de preços e manda o ranking (e alertas, quando vale a pena) para o Telegram e para a tela do computador.

```mermaid
flowchart LR
    A["⏰ Agendador<br/>(Windows / Mac / Linux)"] -->|a cada N horas| B["🐍 vigia.py"]
    B -->|pesquisa| C["🔎 Google Voos"]
    C -->|preços| B
    B -->|guarda| D[("💾 data/<br/>histórico")]
    B -->|ranking + alertas| E["📱 Telegram"]
    B -->|aviso| F["🖥️ Notificação<br/>na tela"]
```

## Como o projeto foi feito

### 1. O problema

Comprar passagem para uma viagem com datas flexíveis (por exemplo, qualquer dia entre 10 e 12/03) e mais de uma cidade possível de saída (por exemplo, São Paulo ou Campinas). O preço muda várias vezes por dia e ninguém quer ficar abrindo o Google Voos toda hora. A ideia foi deixar um "vigia" fazendo isso e avisar só quando valesse a pena.

### 2. As escolhas

| Decisão | Por quê |
|---|---|
| **Python sem servidor** | Um script simples, que roda e termina. Não precisa de banco de dados, nuvem nem servidor ligado. |
| **Google Voos como fonte** | Junta todas as companhias (GOL, LATAM, Azul) num lugar só e não exige chave de API. |
| **Biblioteca [`fli`](https://pypi.org/project/flights/)** | Já sabe montar a busca e ler a resposta do Google Voos. O `search_utils.py` veio do projeto [flightclaw/agents](https://github.com/flightclaw/agents) (licença MIT). |
| **Agendador do próprio sistema** | launchd no Mac, cron no Linux, Agendador de Tarefas no Windows. Se o computador estiver dormindo, a checagem roda quando ele acorda. |
| **Telegram** | Chega no celular de graça, aceita várias pessoas e formatação (negrito, links). |
| **Arquivos JSON em `data/`** | O histórico é pequeno, e um arquivo JSON basta. Fácil de copiar para outro computador. |
| **Faixa de datas** | Em vez de uma data só, testa cada dia de `ida` até `ida_ate` e compara todos. |

### 3. A linha do tempo

```mermaid
timeline
    title Evolução do projeto
    Primeira versão (Mac) : Busca no Google Voos com a fli 0.9 : Histórico e alertas de meta e de queda : Notificação na tela via launchd
    Telegram : Bot com ranking Top 3 : Várias pessoas recebendo : Links que abrem o Google Voos já na busca certa
    Multiplataforma : Instaladores para Mac, Linux e Windows
    Dez/2026, mudança para o Windows : Google passa a recusar a busca antiga (erro 13) : Atualização para a fli 0.11.1, que lê a página de resultados : Notificação do Windows sem abrir janela do PowerShell
    Resumo em blocos : Uma mensagem por grupo de datas : Um bloco por origem : Valor por pessoa e total
```

### 4. O problema de dezembro de 2026

Ao rodar no Windows, todas as buscas voltaram vazias. Sem erro, só "nenhum resultado". A investigação mostrou que o Google tinha mudado a forma de responder:

```mermaid
flowchart TB
    subgraph antes["❌ Antes (fli 0.9)"]
        A1["search_utils.py"] -->|"POST direto na API interna<br/>GetShoppingResults"| A2["Google"]
        A2 -->|"erro 13: recusado<br/>(exige assinatura de navegador)"| A1
    end
    subgraph depois["✅ Depois (fli 0.11.1)"]
        B1["search_utils.py"] -->|"SearchFlights().search()<br/>em BRL, pt-BR"| B2["fli"]
        B2 -->|"abre a página de resultados<br/>do Google Voos"| B3["Google"]
        B3 -->|"HTML com os voos"| B2
        B2 -->|"FlightResult com preço,<br/>trechos e escalas"| B1
    end
    antes ~~~ depois
```

A correção ficou toda dentro do `search_utils.py`. A função `search_with_currency` continua devolvendo os resultados no mesmo formato, então o `vigia.py` não precisou mudar nada na busca.

## Arquitetura

### Os arquivos

```mermaid
flowchart TB
    subgraph codigo["📦 Código (vai para o Git)"]
        V["vigia.py<br/><i>orquestra tudo</i>"]
        S["search_utils.py<br/><i>busca no Google Voos</i>"]
        I["instalar-*.sh / .ps1<br/><i>cria o .venv e agenda</i>"]
        EX["config.exemplo.json"]
    end
    subgraph local["🔒 Só no seu computador (fora do Git)"]
        C["config.json<br/><i>rotas, metas, token do bot</i>"]
        H["data/historico.json"]
        L["data/vigia.log"]
        R["data/relatorio.txt"]
        VE[".venv/"]
    end
    EX -. "copiar e editar" .-> C
    I --> VE
    V --> S
    C --> V
    V <--> H
    V --> L
    V --> R
```

| Arquivo | Papel |
|---|---|
| `vigia.py` | Lê a configuração, roda as buscas, decide os alertas, monta as mensagens e envia. Também tem os comandos `--status`, `--configurar-telegram`, `--pessoas` etc. |
| `search_utils.py` | Ponte com a biblioteca `fli`: busca em reais e devolve os voos num formato estável. |
| `config.json` | Suas rotas, metas e o token do bot. Fica fora do Git porque tem o token. |
| `data/historico.json` | Por rota: todas as checagens (até 500), o menor preço já visto, o último alerta e o detalhe da última busca (top 3 de cada dia e o voo direto mais barato do dia). |
| `data/vigia.log` | Registro de tudo o que aconteceu, com data e hora. |
| `data/relatorio.txt` | O mesmo relatório que `--status` mostra. |
| `instalar-*.sh` / `.ps1` | Cria o ambiente Python, instala as dependências e agenda a tarefa. |

### Uma checagem, passo a passo

```mermaid
sequenceDiagram
    autonumber
    participant AG as ⏰ Agendador
    participant V as vigia.py
    participant S as search_utils.py
    participant G as Google Voos
    participant H as historico.json
    participant T as Telegram
    participant N as Tela

    AG->>V: roda (a cada 3h)
    V->>V: lê config.json e historico.json
    loop cada rota (ex.: GRU→REC, VCP→REC)
        loop cada dia (ex.: 10, 11, 12/03)
            V->>S: buscar(rota, dia)
            S->>G: pesquisa em BRL
            G-->>S: lista de voos
            S-->>V: voos ordenados por preço
            Note over V: até 3 tentativas se vier vazio,<br/>4 s de pausa entre buscas
        end
        V->>V: escolhe o mais barato entre os dias
        V->>H: salva a checagem
        alt abaixo da meta ou queda forte
            V->>T: 🚨 alerta
            V->>N: notificação
        end
    end
    V->>V: escreve relatorio.txt
    V->>T: ✈️ resumo em blocos (uma mensagem por grupo de datas)
```

### Quando o vigia avisa

O vigia não manda alerta toda hora. Ele só avisa quando há novidade:

```mermaid
flowchart TD
    P["Melhor preço desta checagem"] --> M{"Está abaixo da meta<br/>(preco_alvo)?"}
    M -->|sim| J{"Já avisei por um preço<br/>igual ou menor?"}
    J -->|não| A1["🚨 Avisa: abaixo da meta"]
    J -->|sim| Q
    M -->|não| Q{"Caiu pelo menos X%<br/>desde a última checagem?<br/>(queda_minima_percentual)"}
    A1 --> Q
    Q -->|sim| A2["🚨 Avisa: queda de preço"]
    Q -->|não| F["Sem alerta<br/>(o ranking segue normal)"]
    A2 --> REC{"É o menor preço<br/>já visto na rota?"}
    REC -->|sim| A3["+ 'Menor preço já visto'"]
    M -. "voltou para cima da meta" .-> RESET["Zera o último alerta:<br/>a próxima descida avisa de novo"]
```

### O que chega no Telegram

Toda checagem manda um resumo em blocos. As rotas com as mesmas datas e o mesmo destino formam um grupo, e cada grupo vai numa mensagem. Dentro dela há um bloco por origem com as 3 opções mais baratas (sem repetir o mesmo voo), mostrando o valor por pessoa e o total, e um rodapé com o mais barato e o voo direto mais barato do grupo:

```
🟦 GRUPO 1 · 10 a 12 de março
━━━━━━━━━━━━━━━━

📍 SÃO PAULO → RECIFE
🥇 R$ 742 por pessoa · R$ 1.484 para 2
      Qui 11/03 · 06:10 · direto · 3h15 · LATAM
🥈 ...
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

O preço de cada passagem é um link montado pelo próprio `vigia.py`: ele codifica a rota, a data, os passageiros e a classe no parâmetro `tfs` da URL, no mesmo formato que o site usa. Assim, o link abre o Google Voos já na busca certa.

### Agendamento em cada sistema

```mermaid
flowchart LR
    subgraph W["🪟 Windows"]
        W1["instalar-windows.ps1"] --> W2["Agendador de Tarefas<br/>tarefa VigiaPassagens"]
        W2 --> W3[".venv\Scripts\pythonw.exe vigia.py<br/>(sem janela)"]
    end
    subgraph M["🍎 Mac"]
        M1["instalar-mac.sh"] --> M2["launchd"]
    end
    subgraph LX["🐧 Linux"]
        L1["instalar-linux.sh"] --> L2["cron"]
    end
```

No Windows a tarefa usa `pythonw.exe`, que roda sem abrir janela. Ela está configurada para rodar mesmo na bateria e para recuperar a checagem perdida quando o computador volta a ficar disponível.

## Limites conhecidos

- **O computador precisa estar ligado.** Se ele dormir no meio de uma checagem, ela termina quando ele acordar. O envio para o Telegram pode falhar nessa hora, se a internet ainda não tiver voltado, e a checagem seguinte resolve.
- **Só o Google Voos.** Tentamos o Skyscanner, mas ele bloqueia acesso automatizado com captcha ("pressione e segure"). A lista de preços por site dentro do Google Voos (Decolar, MaxMilhas etc.) também exige um navegador de verdade, então ficou de fora.
- **Dependência da `fli`.** Se o Google mudar a página de novo, a correção normalmente é atualizar a biblioteca (`pip install -U flights`) e ajustar o `search_utils.py`.
- **Ritmo.** Intervalos menores que 1 hora ou faixas de datas muito longas podem fazer o Google bloquear temporariamente.
- **Confirme antes de comprar.** Bagagem e taxas podem mudar o valor final no site da companhia.
