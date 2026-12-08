---
name: rodar
description: Busca as passagens mais baratas do vigia agora e manda o resultado no Telegram. Use quando a pessoa mandar /rodar, "rodar", "rode" ou "rode de novo", com ou sem dias (ex.: "rodar 06 07 08", "rode natal 07").
argument-hint: "[dias e, se quiser, a cidade: 06 07 08 natal]"
---

# Rodar a busca de passagens

Pedido: `$ARGUMENTS`

Sem dias no pedido, repita os da última busca da conversa; se não houver, rode sem dias (usa as datas do `config.json`).

1. **Busca rápida.** Na pasta do projeto, com o Python que tem as dependências (`.venv\Scripts\python.exe`; se o caminho da pasta for longo demais para o Windows, `%LOCALAPPDATA%\Temp\vp\Scripts\python.exe`):

   `python comandos.py rodar <pedido>`

   Ela mostra os preços das companhias. Ainda não use `--enviar`.

2. **Preços de agências.** A busca rápida não vê todos. No navegador embutido, abra cada cidade e dia no Google Voos (os links saem de `vigia.link_google_flights`), clique na aba "Menores preços" e espere sumir o "Buscando resultados". Se aparecer CAPTCHA ou página de verificação, pare esta etapa e diga que os preços são só os das companhias.

3. **Confirme os vencedores.** Abra o voo mais barato e o direto mais barato. Se aparecer "não está mais disponível", passe para o seguinte. Anote quem vende e o preço no site da companhia.

4. **Envie no Telegram** uma mensagem só, em blocos curtos: mais barato, direto mais barato e menor total por dia e cidade. Use `vigia.enviar_para_todos`. Sempre o valor por pessoa **e** o total.

5. **Responda na conversa** em português, começando pelo mais barato, e diga o que subiu ou caiu desde a última busca. Nunca mostre o token do bot.
