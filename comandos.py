#!/usr/bin/env python3
"""Busca sob demanda: pelo terminal ou mandando /rodar para o bot do Telegram.

Uso:
    python comandos.py rodar 06 07 08            # busca e mostra no terminal
    python comandos.py rodar 06 07 08 --enviar   # busca e também manda para o Telegram
    python comandos.py ouvir                     # fica esperando os comandos do Telegram
    python comandos.py agencias [--enviar] < precos.json   # compara preços lidos no navegador com o recorde
    python comandos.py paginas                   # links do Google Voos para ler os preços no navegador
    python comandos.py vigiar                    # uma varredura: avisa preço menor que o recorde e passagem nova no orçamento

As cidades, os passageiros e o destino vêm do config.json. Sem dias, usa as datas das rotas.
Só quem está cadastrado no config.json consegue dar comandos ao bot.
"""

import argparse
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import vigia

MAX_DIAS = 7             # limite por pedido, para o Google não bloquear
VALIDADE_PEDIDO = 120    # segundos: pedidos mais velhos que isso, ao ligar, são ignorados
RECORDES = os.path.join(vigia.DADOS, "recordes.json")  # menor preço já visto por dia e o menor direto
QUEDA_MINIMA = 10        # reais no total: diferença menor que isso não vira aviso
FALHAS_PARA_AVISAR = 3   # varreduras seguidas sem nenhum preço
PARADAS_NOVAS = 1        # passagem nova com mais paradas que isso não vira aviso
MANHA = range(7, 12)     # horas em que o resumo da manhã pode sair (uma vez por dia)
AVISO_COMPRA = "⚠️ Confira a bagagem e o valor final antes de pagar."
HORAS_SUMIDA = 12        # passagem que some por esse tempo e volta conta como nova

AJUDA = ("✈️ <b>Como pedir uma busca</b>\n\n"
         "/rodar\n      todas as datas configuradas\n"
         "/rodar 06 07 08\n      só esses dias\n"
         "/rodar 06 a 08\n      um intervalo\n"
         "/rodar 10/02\n      outro mês\n"
         "/rodar natal 07\n      só uma cidade")


# ---------------------------------------------------------------- entender o pedido

def simplificar(texto):
    """Minúsculas e sem acento."""
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def entender_datas(texto, base, hoje=None):
    """Lista de datas do pedido. `base` dá o mês e o ano quando só o dia é informado.

    Aceita "06 07 08", "6, 7 e 8", "06 a 08", "06/01", "06 a 08/01", "6 de janeiro", "10/02/2027".
    Levanta ValueError (com mensagem para o usuário) se a data não existe ou já passou.
    """
    hoje = hoje or date.today()
    texto = re.sub(r"\b\d+\s*(adultos?|pessoas?|passageiros?)\b", " ", simplificar(texto))
    for n, mes in enumerate(vigia.MESES, 1):
        texto = re.sub(rf"(\d)\s*(?:de\s+)?{simplificar(mes)}\b(?:\s+de\s+(\d{{4}}))?",
                       lambda m, n=n: f"{m[1]}/{n}" + (f"/{m[2]}" if m[2] else ""), texto)

    achados = list(re.finditer(r"(?<!\d)(\d{1,2})(?:/(\d{1,2})(?:/(\d{4}|\d{2}))?)?(?![\d/])", texto))
    if re.search(r"\d", texto) and not achados:
        raise ValueError("Não entendi as datas. Exemplo: 06 07 08")

    datas, mes, ano = [], None, None
    for m in reversed(achados):  # de trás para a frente: em "06 a 08/01", o 06 herda o mês do 08
        if m[2]:
            mes = int(m[2])
            ano = int(m[3]) + (2000 if len(m[3]) == 2 else 0) if m[3] else None
        try:
            if mes is None:
                d = date(base.year, base.month, int(m[1]))
            elif ano:
                d = date(ano, mes, int(m[1]))
            else:
                d = date(hoje.year, mes, int(m[1]))
                if d < hoje:
                    d = date(hoje.year + 1, mes, int(m[1]))
        except ValueError:
            raise ValueError(f"A data {m[0]} não existe.") from None
        if d < hoje:
            raise ValueError(f"O dia {d:%d/%m/%Y} já passou.")
        datas.insert(0, d)

    todas = set(datas)
    for i in range(len(achados) - 1):
        if re.fullmatch(r"\s*(a|ate|-)\s*", texto[achados[i].end():achados[i + 1].start()]):
            ini, fim = datas[i], datas[i + 1]
            if fim < ini:
                raise ValueError(f"O intervalo {ini:%d/%m} a {fim:%d/%m} está invertido.")
            if (fim - ini).days >= MAX_DIAS:
                raise ValueError(f"Peça no máximo {MAX_DIAS} dias por vez.")
            todas |= {ini + timedelta(days=n) for n in range((fim - ini).days + 1)}
    if len(todas) > MAX_DIAS:
        raise ValueError(f"Peça no máximo {MAX_DIAS} dias por vez.")
    return sorted(todas)


def entender_pedido(texto, cfg):
    """(rotas, datas) do pedido; rotas sem repetir a mesma origem por causa das datas."""
    rotas = {}
    for r in cfg.get("rotas", []):
        base = {k: v for k, v in r.items() if k not in ("nome", "ida_ate", "preco_alvo")}
        rotas.setdefault(tuple(sorted((k, v) for k, v in base.items() if k != "ida")), base)
    rotas = list(rotas.values())
    if not rotas:
        raise ValueError("Nenhuma rota no config.json.")

    limpo = simplificar(texto)
    escolhidas = [r for r in rotas
                  if re.search(rf"\b{re.escape(simplificar(vigia.nome_cidade(r, 'origem')))}\b", limpo)
                  or re.search(rf"\b{r['origem'].lower()}\b", limpo)]

    datas = entender_datas(texto, date.fromisoformat(cfg["rotas"][0]["ida"]))
    if not datas:
        datas = sorted({date.fromisoformat(d) for r in cfg["rotas"] for d in vigia.datas_ida(r)})[:MAX_DIAS]
    if not datas:
        raise ValueError("As datas do config.json já passaram. Diga os dias, por exemplo: 06 07 08")
    return escolhidas or rotas, datas


# ---------------------------------------------------------------- buscar e montar a mensagem

def cabe(o, r):
    """O voo respeita o orçamento (`orcamento`, total) e a duração máxima (`duracao_maxima`, em minutos) da rota?

    Conexão por conta própria nunca serve: se o primeiro voo atrasar, a pessoa pode perder o segundo.
    """
    if o.get("conta_propria"):
        return False
    if r.get("orcamento") and o["preco"] > r["orcamento"]:
        return False
    limite = r.get("duracao_maxima")
    return not limite or not o.get("duracao") or o["duracao"] <= limite


def buscar_tudo(rotas, datas):
    """(lista de (opção, rota), lista de (rota, data) sem resposta)."""
    achados, falhas = [], []
    for n, (r, d) in enumerate([(r, d) for r in rotas for d in datas]):
        if n:
            time.sleep(vigia.PAUSA_ENTRE_BUSCAS)
        rota, ops = {**r, "ida": d.isoformat()}, []
        for tentativa in range(2):
            try:
                ops, cod_moeda = vigia.buscar(rota, d.isoformat())
                if ops and cod_moeda != "BRL":  # fora do Brasil o Google pode responder em outra moeda
                    vigia.log(f"Comando: preços em {cod_moeda}, ignorados")
                    ops = []
            except Exception as e:
                vigia.log(f"Comando: {r['origem']} {d}: erro na busca: {type(e).__name__}")
            if ops:
                break
            time.sleep(vigia.PAUSA_ENTRE_BUSCAS)
        achados += [(o, rota) for o in ops if cabe(o, rota)]
        if not ops:
            falhas.append((rota, d))
    achados.sort(key=lambda t: (t[0]["preco"], t[0].get("duracao") or 0))
    return achados, falhas


def preco_link(o, r, texto):
    link = o.get("link") or vigia.link_google_flights(r, o["data_ida"]) + "&tfu=EgoIABAAGAAgAigB"  # aba "Menores preços"
    return f'<a href="{html.escape(link)}">{texto}</a>'


def horario(o):
    n = o.get("dias_depois")
    return f"{o['sai']} → {o['chega']}" + (f" (+{n} dia{'s' if n > 1 else ''})" if n else "")


def detalhes(o):
    cia = {"G3": "Gol"}.get(o["cia"]) or vigia.SITES_CIAS.get(o["cia"], (o["cia_nome"], None))[0]
    return [f"      {vigia.dia_br(o['data_ida'])} · {horario(o)}",
            f"      {vigia.linha_paradas(o)} · {vigia.duracao(o.get('duracao'))} · {html.escape(cia)}"]


def bloco(titulo, o, r):
    e = html.escape
    return "\n".join([f"{vigia.SEPARADOR}\n<b>{titulo}</b>",
                      f"📍 {e(vigia.nome_cidade(r, 'origem'))} → {e(vigia.nome_cidade(r, 'destino'))}",
                      preco_link(o, r, f"<b>{vigia.valores(o, r)}</b>"), *detalhes(o)])


def datas_texto(datas):
    """"02, 03 e 04 de janeiro"; com meses diferentes, "31/12 e 01/01"."""
    mesmo_mes = len({(d.year, d.month) for d in datas}) == 1
    dias = [f"{d:%d}" if mesmo_mes else f"{d:%d/%m}" for d in datas]
    texto = dias[0] if len(dias) == 1 else f"{', '.join(dias[:-1])} e {dias[-1]}"
    return texto + (f" de {vigia.MESES[datas[0].month - 1]}" if mesmo_mes else "")


def resumo_viagem(rotas, datas):
    """"02, 03 e 04 de janeiro · 2 adultos · até 10h30"."""
    r0 = rotas[0]
    adultos = max(1, int(r0.get("adultos", 1)))
    return (f"{datas_texto(datas)} · {adultos} adulto{'s' if adultos > 1 else ''} · "
            f"{'ida e volta' if r0.get('volta') else 'só ida'}"
            + (f" · até {vigia.duracao(r0['duracao_maxima'])}" if r0.get("duracao_maxima") else ""))


def passagem(o, r, *extras):
    """Cidade, preço com link e detalhes do voo; cada extra vira mais uma linha."""
    e = html.escape
    linhas = [f"📍 <b>{e(vigia.nome_cidade(r, 'origem').upper())} → {e(vigia.nome_cidade(r, 'destino').upper())}</b>",
              preco_link(o, r, f"<b>{vigia.valores(o, r)}</b>"), *detalhes(o)]
    return "\n".join(linhas + [f"      {x}" for x in extras if x])


def secao(titulo, *passagens):
    return f"<b>{titulo}</b>\n\n{vigia.LINHA}\n" + "\n\n".join(passagens)


def saldo(o, r):
    """Quanto sobra ou falta para o orçamento (total) da rota."""
    if not r.get("orcamento"):
        return ""
    dif = r["orcamento"] - o["preco"]
    return f"Sobram {vigia.moeda(dif)}" if dif >= 0 else f"Passa {vigia.moeda(-dif)} do orçamento"


def mesmo_preco(o, r, achados):
    """Outro horário da mesma cidade e do mesmo dia pelo mesmo preço."""
    for p, q in achados:
        if (q["origem"], p["data_ida"], p["preco"]) == (r["origem"], o["data_ida"], o["preco"]) and p["sai"] != o["sai"]:
            return f"Mesmo preço: {horario(p)}"
    return ""


def direto_mais_barato(achados):
    return next((t for t in achados if t[0]["paradas"] == 0), None)


def montar_mensagem(rotas, datas, achados, falhas):
    e = html.escape
    r0 = rotas[0]
    adultos = max(1, int(r0.get("adultos", 1)))
    topo = (f"🔎 <b>MENOR PREÇO PARA {e(vigia.nome_cidade(r0, 'destino').upper())}</b>\n{resumo_viagem(rotas, datas)}")
    if not achados:
        if len(falhas) < len(rotas) * len(datas):
            return topo + "\n\n" + (f"Nada até {vigia.moeda(r0['orcamento'])} por enquanto." if r0.get("orcamento")
                                    else "Só achei voos longos demais.")
        return topo + "\n\n⚠️ O Google Voos não devolveu nenhum preço agora. Tente de novo em alguns minutos."
    partes = [topo + "\nToque no preço para abrir no Google Voos"]

    melhor, direto = achados[0], direto_mais_barato(achados)
    e_direto = melhor[0]["paradas"] == 0
    partes.append(secao("🏆 MAIS BARATO, E É DIRETO" if e_direto else "🏆 MAIS BARATO",
                        passagem(*melhor, mesmo_preco(*melhor, achados), saldo(*melhor))))
    if direto and not e_direto:
        partes.append(secao("✈️ DIRETO MAIS BARATO", passagem(*direto, saldo(*direto))))

    linhas = []
    for d in datas:
        linhas.append(f"<b>{vigia.dia_br(d.isoformat())}</b>")
        vistas = set()
        for o, r in achados:  # já vem do mais barato para o mais caro
            cidade = vigia.nome_cidade(r, "origem")
            if o["data_ida"] == d.isoformat() and cidade not in vistas:
                vistas.add(cidade)
                linhas.append("      " + preco_link(o, r, f"{e(cidade)} {vigia.moeda(o['preco'])}")
                              + (" (direto)" if o["paradas"] == 0 else "") + (" 🏆" if o is melhor[0] else ""))
        for r, f in falhas:
            if f == d:
                vistas.add(vigia.nome_cidade(r, "origem"))
                linhas.append(f"      {e(vigia.nome_cidade(r, 'origem'))}: sem preço agora")
        for r in rotas:
            if vigia.nome_cidade(r, "origem") not in vistas:
                linhas.append(f"      {e(vigia.nome_cidade(r, 'origem'))}: " + (f"nada até {vigia.moeda(r['orcamento'])}" if r.get("orcamento")
                                                                                  else "só voos longos demais"))
    partes.append(secao(f"📊 {'MENOR TOTAL PARA ' + str(adultos) if adultos > 1 else 'MENOR PREÇO'}, POR DIA", "\n".join(linhas)))
    partes.append(f"{AVISO_COMPRA}\n\n<i>Buscado em {datetime.now():%d/%m %H:%M}</i>")
    return "\n\n".join(partes)


def montar_orcamento(rotas, datas, achados):
    """O que cabe no orçamento: a mais barata de cada cidade e o voo direto."""
    limite = rotas[0]["orcamento"]
    e = html.escape
    por_cidade = {}
    for o, r in achados:
        por_cidade.setdefault(r["origem"], (o, r))
    cabem = list(por_cidade.values())  # a busca já descarta o que passa do orçamento
    partes = [f"🔎 <b>{e(vigia.nome_cidade(rotas[0], 'destino').upper())} ATÉ {vigia.moeda(limite)}</b>\n"
              f"{resumo_viagem(rotas, datas)}\nToque no preço para abrir no Google Voos"]
    if cabem:
        partes.append(secao("✅ CABE NO ORÇAMENTO", *(passagem(*t, saldo(*t)) for t in cabem)))
    else:
        partes.append("Nada dentro do orçamento por enquanto.")
    direto = direto_mais_barato(achados)
    if direto and all(direto[0] is not o for o, _ in por_cidade.values()):
        partes.append(secao("✈️ DIRETO MAIS BARATO", passagem(*direto, saldo(*direto))))
    partes.append(f"🔔 Agora só aviso se ficar mais barato que o já visto ou se aparecer passagem nova até {vigia.moeda(limite)}.\n\n"
                  f"<i>Buscado em {datetime.now():%d/%m %H:%M}</i>")
    return "\n\n".join(partes)


def fotografia(achados):
    """Os preços de agora, para comparar no resumo da manhã."""
    direto = direto_mais_barato(achados)
    return {"quando": datetime.now().isoformat(timespec="minutes"), "melhor": achados[0][0]["preco"],
            "direto": direto[0]["preco"] if direto else None}


def montar_manha(rotas, datas, achados, antes):
    e = html.escape

    def mudanca(preco, chave):
        velho = antes.get(chave)
        if velho is None:
            return ""
        if abs(preco - velho) < QUEDA_MINIMA:
            return " (igual)"
        return f" {'⬇️ caiu' if preco < velho else '⬆️ subiu'} {vigia.moeda(abs(preco - velho))}"

    melhor, direto = achados[0], direto_mais_barato(achados)
    topo = (f"☀️ <b>PREÇOS DE HOJE CEDO</b>\n{e(vigia.nome_cidade(rotas[0], 'destino'))} · {resumo_viagem(rotas, datas)}")
    if antes:
        caiu = [k for k, t in (("melhor", melhor), ("direto", direto))
                if t and antes.get(k) is not None and t[0]["preco"] <= antes[k] - QUEDA_MINIMA]
        topo += (f"\nDesde {datetime.fromisoformat(antes['quando']):%d/%m %H:%M}, "
                 + ("ficou mais barato! ⬇️" if caiu else "nada ficou mais barato."))
    partes = [topo, secao("🏆 MAIS BARATO" + mudanca(melhor[0]["preco"], "melhor"), passagem(*melhor))]
    if direto and direto[0] is not melhor[0]:
        partes.append(secao("✈️ DIRETO MAIS BARATO" + mudanca(direto[0]["preco"], "direto"), passagem(*direto)))
    usadas = {melhor[1]["origem"]} | ({direto[1]["origem"]} if direto else set())
    outra = next((t for t in achados if t[1]["origem"] not in usadas), None)
    if outra:
        partes.append(secao("➕ OUTRA OPÇÃO", passagem(*outra)))
    partes.append(f"<i>Buscado em {datetime.now():%d/%m %H:%M}</i>")
    return "\n\n".join(partes)


def montar_direto(rotas, datas, achados, queda):
    """Aviso de quando só o voo direto ficou mais barato."""
    _, _, o, r, antes = queda
    partes = [f"🔔 <b>O VOO DIRETO CAIU!</b>\n{html.escape(vigia.nome_cidade(r, 'destino'))} · {resumo_viagem(rotas, datas)}\n"
              "Toque no preço para abrir no Google Voos",
              secao("✈️ DIRETO MAIS BARATO ⬇️",
                    passagem(o, r, f"Antes: {vigia.moeda(antes)} · caiu {vigia.moeda(antes - o['preco'])}"))]
    if achados[0][0] is not o:
        partes.append(secao("🏆 MAIS BARATO", passagem(*achados[0])))
    partes.append(f"{AVISO_COMPRA}\n\n<i>Buscado em {datetime.now():%d/%m %H:%M}</i>")
    return "\n\n".join(partes)


def rodar(texto, cfg):
    rotas, datas = entender_pedido(texto, cfg)
    return montar_mensagem(rotas, datas, *buscar_tudo(rotas, datas))


# ---------------------------------------------------------------- varredura (avisa só quando o preço cai)

def quedas(achados, datas, recordes):
    """[(chave, titulo, opcao, rota, recorde_anterior)]: menor preço de cada dia e menor voo direto do período.

    Chave sem recorde ainda: o preço atual vira o recorde, sem aviso. Acima do `orcamento` da rota (total) não avisa.
    """
    if not achados:
        return []
    r0 = achados[0][1]
    grupo = f"{r0['destino']}-{r0.get('adultos', 1)}ad"
    candidatos = [(f"{grupo}-{d}", vigia.dia_br(d.isoformat()), [t for t in achados if t[0]["data_ida"] == d.isoformat()])
                  for d in datas]
    candidatos.append((f"{grupo}-direto-{datas[0]}..{datas[-1]}", "Voo direto", [t for t in achados if t[0]["paradas"] == 0]))
    saida = []
    for chave, titulo, lista in candidatos:
        if not lista:
            continue
        o, r = lista[0]  # achados já vem do mais barato para o mais caro
        antes = recordes.get(chave)
        if antes is None:
            recordes[chave] = o["preco"]
        elif o["preco"] <= antes - QUEDA_MINIMA and o["preco"] <= (r.get("orcamento") or float("inf")):
            saida.append((chave, titulo, o, r, antes))
    return saida


def novas(achados, vistos):
    """[(chave, opcao, rota)]: passagens dentro do `orcamento` e com poucas paradas que ainda não foram avisadas.

    `vistos` guarda, por voo, o preço avisado e quando ele apareceu pela última vez. O voo volta a contar como novo
    se ficar mais barato que o avisado ou se passar HORAS_SUMIDA sem aparecer.
    """
    agora = datetime.now()
    saida, chaves = [], set()
    for o, r in achados:
        if not r.get("orcamento") or o["preco"] > r["orcamento"] or o["paradas"] > PARADAS_NOVAS:
            continue
        chave = f"{r['origem']}-{r['destino']}-{o['data_ida']}-{o['sai']}-{o['chega']}-{o['paradas']}"
        if chave in chaves:  # achados já vem do mais barato para o mais caro
            continue
        chaves.add(chave)
        v = vistos.get(chave)
        if (v and o["preco"] > v["preco"] - QUEDA_MINIMA
                and agora - datetime.fromisoformat(v["visto"]) < timedelta(hours=HORAS_SUMIDA)):
            v["visto"] = agora.isoformat(timespec="seconds")
        else:
            saida.append((chave, o, r))
    return saida


def anotar_vistas(lista_novas, vistos):
    for chave, o, _ in lista_novas:
        vistos[chave] = {"preco": o["preco"], "visto": datetime.now().isoformat(timespec="seconds")}


def montar_aviso(lista, lista_novas=()):
    limite = next((vigia.moeda(r["orcamento"]) for _, _, r in lista_novas), "")
    partes = ["🔔 <b>ACHEI MAIS BARATO!</b>" if lista else f"🆕 <b>PASSAGEM NOVA ATÉ {limite}</b>"]
    vistos = set()
    for _, titulo, o, r, antes in sorted(lista, key=lambda q: q[2]["preco"]):
        if id(o) in vistos:  # o mais barato do dia também é o direto mais barato
            continue
        vistos.add(id(o))
        nome = "✈️ VOO DIRETO" if titulo == "Voo direto" else f"⬇️ {titulo.upper()}"
        vende = f"\n      Vende: {html.escape(o['vende'])}" if o.get("vende") else ""
        partes.append(bloco(nome, o, r) + vende + f"\n      Antes: {vigia.moeda(antes)} · caiu {vigia.moeda(antes - o['preco'])}")
    for _, o, r in lista_novas:
        if id(o) not in vistos:
            vende = f"\n      Vende: {html.escape(o['vende'])}" if o.get("vende") else ""
            partes.append(bloco(f"🆕 {vigia.dia_br(o['data_ida']).upper()}", o, r) + vende)
    partes.append("⚡ Preço bom some rápido. Toque no preço para abrir.\n"
                  f"<i>Visto em {datetime.now():%d/%m %H:%M}</i>")
    return "\n\n".join(partes)


def vigiar(cfg):
    """Uma varredura das rotas e datas do config.json."""
    try:
        rotas, datas = entender_pedido("", cfg)
    except ValueError as erro:
        vigia.log(f"Varredura: {erro}")
        return
    tg = cfg.get("alertas", {}).get("telegram") or {}
    achados, falhas = buscar_tudo(rotas, datas)
    estado = vigia.ler_json(RECORDES, None) or {"recordes": dict(cfg.get("recordes_iniciais") or {})}
    recordes = estado.setdefault("recordes", {})

    if not achados and len(falhas) < len(rotas) * len(datas):  # o Google respondeu, mas nada serve
        estado["falhas"], estado["ultima"] = 0, f"{datetime.now():%Y-%m-%d %H:%M}"
        vigia.salvar_json(RECORDES, estado)
        vigia.log("Varredura: nenhuma passagem dentro do limite")
        return
    if not achados:
        estado["falhas"] = estado.get("falhas", 0) + 1
        vigia.log(f"Varredura sem nenhum preço ({estado['falhas']} seguida(s))")
        if estado["falhas"] == FALHAS_PARA_AVISAR:
            vigia.enviar_para_todos(tg, "⚠️ A varredura não está conseguindo ler os preços do Google Voos. "
                                        "Continuo tentando; até lá, posso não avisar de uma queda.")
        vigia.salvar_json(RECORDES, estado)
        return

    estado["falhas"] = 0
    lista, vistos = quedas(achados, datas, recordes), estado.setdefault("vistos", {})
    lista_novas = novas(achados, vistos)
    agora = datetime.now()

    # viagem ou orçamento mudou: manda o quadro do orçamento, que já mostra o que existe hoje
    viagem = "|".join(sorted(f"{r['origem']}-{r['destino']}-{r.get('orcamento')}-{r.get('duracao_maxima')}-{r.get('adultos', 1)}"
                             for r in rotas) + [d.isoformat() for d in datas])
    mudou = estado.get("viagem") != viagem
    if mudou:
        inicial = (montar_orcamento(rotas, datas, achados) if rotas[0].get("orcamento")
                   else montar_mensagem(rotas, datas, achados, falhas))
        if vigia.enviar_para_todos(tg, inicial):
            estado["viagem"], estado["manha"], estado["foto"] = viagem, f"{agora:%Y-%m-%d}", fotografia(achados)
            for chave, _, o, _, _ in lista:
                recordes[chave] = o["preco"]
            anotar_vistas(lista_novas, vistos)
    elif lista or lista_novas:
        so_direto = not lista_novas and len(lista) == 1 and lista[0][1] == "Voo direto"
        aviso = montar_direto(rotas, datas, achados, lista[0]) if so_direto else montar_aviso(lista, lista_novas)
        # sem envio, nada é anotado e o aviso sai na próxima
        if vigia.enviar_para_todos(tg, aviso):
            for chave, _, o, _, _ in lista:
                recordes[chave] = o["preco"]
            anotar_vistas(lista_novas, vistos)

    hoje = f"{agora:%Y-%m-%d}"
    if not mudou and agora.hour in MANHA and estado.get("manha") != hoje:
        if vigia.enviar_para_todos(tg, montar_manha(rotas, datas, achados, estado.get("foto") or {})):
            estado["manha"] = hoje
    if agora.hour >= MANHA.start and estado.get("manha") == hoje or agora.hour >= MANHA.stop:
        estado["foto"] = fotografia(achados)  # de madrugada não muda: a manhã compara com a noite anterior
    estado["ultima"] = f"{datetime.now():%Y-%m-%d %H:%M}"
    vigia.salvar_json(RECORDES, estado)
    vigia.log(f"Varredura: menor {vigia.moeda(achados[0][0]['preco'])}, {len(lista)} queda(s), {len(lista_novas)} nova(s)")


def paginas(cfg):
    """Páginas do Google Voos das rotas e datas do config.json, com os limites para filtrar os voos."""
    rotas, datas = entender_pedido("", cfg)
    return {"limite_minutos": max((r.get("duracao_maxima") or 9999) for r in rotas),
            "orcamento": max((r.get("orcamento") or 0) for r in rotas),
            "paginas": [{"origem": r["origem"], "data": d.isoformat(),
                         "link": vigia.link_google_flights({**r, "ida": d.isoformat()}, d.isoformat())}
                        for d in datas for r in rotas]}


def agencias(cfg, linhas, enviar):
    """Compara preços lidos no navegador (que incluem agências) com os recordes e com as passagens já avisadas.

    Cada linha: origem, data (AAAA-MM-DD), preco (total), sai, chega, dias_depois, paradas, minutos, cia e,
    se confirmado, vende e link (sem link, o preço abre no Google Voos). Sem `enviar` só mostra o que merece aviso, para conferir antes.
    """
    rotas, datas = entender_pedido("", cfg)
    por_origem = {r["origem"]: r for r in rotas}
    validas = {d.isoformat() for d in datas}
    achados = []
    for x in linhas:
        r = por_origem.get(x["origem"])
        if r is None or x["data"] not in validas:
            print(f"Ignorado (fora das rotas ou datas): {x['origem']} {x['data']}")
            continue
        preco = float(x["preco"])
        achados.append(({"preco": preco, "por_pessoa": preco / max(1, int(r.get("adultos", 1))),
                         "data_ida": x["data"], "cia": "", "cia_nome": x.get("cia") or "?",
                         "sai": x["sai"], "chega": x["chega"], "dias_depois": int(x.get("dias_depois") or 0),
                         "paradas": int(x["paradas"]), "escalas": [], "duracao": x.get("minutos"),
                         "vende": x.get("vende"), "link": x.get("link")}, {**r, "ida": x["data"]}))
    achados = [t for t in achados if cabe(*t)]
    achados.sort(key=lambda t: (t[0]["preco"], t[0].get("duracao") or 0))

    estado = vigia.ler_json(RECORDES, {})
    recordes = estado.setdefault("recordes", {})
    lista, vistos = quedas(achados, datas, recordes), estado.setdefault("vistos", {})
    lista_novas = novas(achados, vistos)
    vigia.salvar_json(RECORDES, estado)  # as que continuam à venda
    if not lista and not lista_novas:
        menor = vigia.moeda(achados[0][0]["preco"]) if achados else "nenhum preço"
        vigia.log(f"Agências: menor {menor}, nada abaixo do recorde nem passagem nova")
        return
    for _, titulo, o, r, antes in lista:
        print(f"ABAIXO DO RECORDE | {titulo} | {r['origem']} {o['data_ida']} {o['sai']}-{o['chega']} | "
              f"{vigia.moeda(o['preco'])} (recorde {vigia.moeda(antes)})")
    for _, o, r in lista_novas:
        print(f"PASSAGEM NOVA | {r['origem']} {o['data_ida']} {o['sai']}-{o['chega']} | {vigia.moeda(o['preco'])}")
    if not enviar:
        print("Nada foi enviado. Confirme no navegador e rode de novo com --enviar.")
        return
    if vigia.enviar_para_todos(cfg.get("alertas", {}).get("telegram") or {}, montar_aviso(lista, lista_novas)):
        for chave, _, o, _, _ in lista:
            recordes[chave] = o["preco"]
        anotar_vistas(lista_novas, vistos)
        vigia.salvar_json(RECORDES, estado)
        vigia.log(f"Agências: {len(lista)} queda(s) e {len(lista_novas)} passagem(ns) nova(s) avisada(s) no Telegram")
    else:
        vigia.log("Agências: não consegui enviar o aviso no Telegram")


# ---------------------------------------------------------------- Telegram

def api(token, metodo, espera=20, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{metodo}",
                                 data=urllib.parse.urlencode(params).encode())
    with urllib.request.urlopen(req, timeout=espera) as resp:
        return json.load(resp).get("result")


def responder(token, chat, texto, cfg):
    """Trata uma mensagem de alguém já cadastrado."""
    m = re.match(r"\s*/?(rodar|rode|roda|buscar|busca)(?:@\w+)?(?:\s+(.*))?$", texto, re.I | re.S)
    if not m:
        vigia.enviar_telegram(token, chat, AJUDA)
        return
    try:
        rotas, datas = entender_pedido(m[2] or "", cfg)
    except ValueError as erro:
        vigia.enviar_telegram(token, chat, f"⚠️ {html.escape(str(erro))}\n\n{AJUDA}")
        return
    n = len(rotas) * len(datas)
    vigia.log(f"Comando do Telegram: {n} busca(s)")
    vigia.enviar_telegram(token, chat, f"🔎 Buscando {', '.join(f'{d:%d/%m}' for d in datas)}… "
                                       f"leva cerca de {max(1, round(n * 6 / 60))} min.")
    try:
        msg = montar_mensagem(rotas, datas, *buscar_tudo(rotas, datas))
    except Exception as erro:
        vigia.log(f"Comando do Telegram falhou: {type(erro).__name__}: {erro}")
        msg = "⚠️ A busca falhou. Tente de novo em alguns minutos."
    vigia.enviar_telegram(token, chat, msg)


def desistir(motivo):
    vigia.log(motivo)  # ligado pelo Windows não há tela: o motivo precisa ficar no registro
    sys.exit(1)


def ouvir():
    cfg = vigia.ler_json(vigia.CONFIG, {})
    token = ((cfg.get("alertas", {}).get("telegram") or {}).get("bot_token") or "").strip()
    if not token:
        sys.exit("Configure o bot primeiro (bot_token em config.json).")
    inicio, offset, conflitos, ultimo, fim_ultimo, estranhos = time.time(), 0, 0, None, 0, set()
    ligado = False
    while True:
        try:
            if not ligado:
                api(token, "setMyCommands", commands=json.dumps([
                    {"command": "rodar", "description": "Buscar passagens (ex.: /rodar 06 07 08)"},
                    {"command": "ajuda", "description": "Como pedir uma busca"}]))
                ligado = True
                vigia.log("Ouvindo comandos do Telegram")
            novas = api(token, "getUpdates", espera=65, offset=offset, timeout=50,
                        allowed_updates=json.dumps(["message"]))
            conflitos = 0
        except urllib.error.HTTPError as e:
            if e.code in (401, 404):
                desistir("O Telegram recusou o token do bot.")
            conflitos += e.code == 409
            if conflitos >= 5:
                desistir("Já existe outro programa ouvindo este bot. Feche o outro e tente de novo.")
            time.sleep(10)
            continue
        except Exception:  # sem internet, computador voltando da suspensão...
            time.sleep(10)
            continue

        for u in novas or []:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat, texto = str((msg.get("chat") or {}).get("id", "")), msg.get("text") or ""
            if not texto or msg.get("date", 0) < inicio - VALIDADE_PEDIDO:
                continue
            cfg = vigia.ler_json(vigia.CONFIG, {})  # relê: rotas e pessoas podem ter mudado
            tg = cfg.get("alertas", {}).get("telegram") or {}
            if chat not in {str(d["chat_id"]) for d in vigia.destinatarios(tg)}:
                if chat not in estranhos:
                    estranhos.add(chat)
                    vigia.log(f"Mensagem ignorada de um chat não cadastrado: {chat}")
                continue
            pedido = (chat, simplificar(texto).strip())
            if pedido == ultimo and msg["date"] <= fim_ultimo:
                continue  # o mesmo pedido, repetido enquanto a busca rodava
            try:
                responder(token, chat, texto, cfg)
            except Exception as e:
                vigia.log(f"Erro ao responder no Telegram: {type(e).__name__}: {e}")
            ultimo, fim_ultimo = pedido, time.time()


def main():
    for saida in (sys.stdout, sys.stderr):
        if saida is not None:
            saida.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Busca de passagens sob demanda")
    sub = p.add_subparsers(dest="acao", required=True)
    pr = sub.add_parser("rodar", help="busca agora")
    pr.add_argument("pedido", nargs="*", help="dias e, se quiser, a cidade (ex.: 06 07 08 natal)")
    pr.add_argument("--enviar", action="store_true", help="manda o resultado para o Telegram")
    sub.add_parser("ouvir", help="espera os comandos do Telegram")
    sub.add_parser("vigiar", help="uma varredura: avisa só se o preço cair")
    sub.add_parser("paginas", help="links do Google Voos para ler os preços no navegador")
    pa = sub.add_parser("agencias", help="compara preços lidos no navegador (JSON na entrada) com o recorde")
    pa.add_argument("--enviar", action="store_true", help="avisa no Telegram o que estiver abaixo do recorde")
    a = p.parse_args()

    if a.acao == "ouvir":
        try:
            ouvir()
        except KeyboardInterrupt:
            print("Parado.")
        return
    cfg = vigia.ler_json(vigia.CONFIG, None)
    if cfg is None:
        sys.exit("Não achei config.json.")
    if a.acao == "agencias":
        agencias(cfg, json.loads(sys.stdin.buffer.read().decode("utf-8-sig")), a.enviar)
        return
    if a.acao == "vigiar":
        vigiar(cfg)
        return
    try:
        if a.acao == "paginas":
            print(json.dumps(paginas(cfg), ensure_ascii=False, indent=1))
            return
        msg = rodar(" ".join(a.pedido), cfg)
    except ValueError as erro:
        sys.exit(str(erro))
    print(html.unescape(re.sub(r"<[^>]+>", "", msg)))
    if a.enviar:
        ok = vigia.enviar_para_todos(cfg.get("alertas", {}).get("telegram") or {}, msg)
        print("\nEnviado no Telegram." if ok else "\nNão consegui enviar no Telegram (veja data/vigia.log).")


if __name__ == "__main__":
    main()
