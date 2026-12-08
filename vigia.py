#!/usr/bin/env python3
"""Vigia de passagens: checa as rotas do config.json no Google Flights e avisa quando o preço cai.

Feito para rodar agendado (launchd no Mac, cron no Linux, Agendador de Tarefas no Windows).
A busca usa a biblioteca `fli` e o search_utils.py do projeto flightclaw/agents (licença MIT).

Uso:
    python vigia.py                       # checa todas as rotas uma vez
    python vigia.py --teste-alerta        # só envia um alerta de teste
    python vigia.py --status              # mostra o relatório atual
    python vigia.py --configurar-telegram # conecta o bot do Telegram e envia o resumo
    python vigia.py --enviar-resumo       # envia o resumo atual para o Telegram
"""

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

PASTA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PASTA)

CONFIG = os.path.join(PASTA, "config.json")
DADOS = os.path.join(PASTA, "data")
HISTORICO = os.path.join(DADOS, "historico.json")
LOG = os.path.join(DADOS, "vigia.log")
RELATORIO = os.path.join(DADOS, "relatorio.txt")

PAUSA_ENTRE_BUSCAS = 4  # segundos, para não sobrecarregar o Google Flights
OPCOES_POR_DIA = 3

DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
CLASSES_PT = {"ECONOMY": "Econômica", "PREMIUM_ECONOMY": "Premium Economy",
              "BUSINESS": "Executiva", "FIRST": "Primeira classe"}
SITES_CIAS = {
    "G3": ("GOL", "https://www.voegol.com.br"),
    "LA": ("LATAM", "https://www.latamairlines.com/br/pt"),
    "JJ": ("LATAM", "https://www.latamairlines.com/br/pt"),
    "AD": ("Azul", "https://www.voeazul.com.br"),
    "2Z": ("Voepass", "https://www.voepass.com.br"),
}


# ---------------------------------------------------------------- utilidades

def log(msg):
    linha = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(linha)
    os.makedirs(DADOS, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(linha + "\n")


def ler_json(caminho, padrao):
    if not os.path.exists(caminho):
        return padrao
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def salvar_json(caminho, dados):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, indent=2, ensure_ascii=False)
    os.replace(tmp, caminho)


def chave_rota(r):
    k = f"{r['origem']}-{r['destino']}-{r['ida']}"
    if r.get("ida_ate"):
        k += f"..{r['ida_ate']}"
    if r.get("volta"):
        k += f"-volta-{r['volta']}"
    return k + f"-{r.get('classe', 'ECONOMY')}-{r.get('adultos', 1)}ad"


def datas_ida(r):
    inicio = date.fromisoformat(r["ida"])
    fim = date.fromisoformat(r.get("ida_ate") or r["ida"])
    hoje = date.today()
    d = inicio
    while d <= fim:
        if d >= hoje:
            yield d.isoformat()
        d += timedelta(days=1)


def moeda(valor, codigo="BRL"):
    from search_utils import currency_symbol
    texto = f"{int(valor + 0.5):,}".replace(",", ".")
    return f"{currency_symbol(codigo)} {texto}"


def dia_br(iso):
    d = date.fromisoformat(iso)
    return f"{DIAS_SEMANA[d.weekday()]} {d:%d/%m}"


def duracao(minutos):
    if not minutos:
        return "?"
    h, m = divmod(int(minutos), 60)
    return f"{h}h{m:02d}" if m else f"{h}h"


def _pb_varint(n):
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | 0x80 if n else b)
        if not n:
            return bytes(out)


def _pb_bytes(campo, dados):
    return _pb_varint(campo << 3 | 2) + _pb_varint(len(dados)) + dados


def _pb_int(campo, n):
    return _pb_varint(campo << 3) + _pb_varint(n)


def link_google_flights(r, data_ida):
    """Link que abre o Google Voos já na busca certa (rota, data, passageiros e classe)."""
    paradas = {"NON_STOP": 0, "ONE_STOP": 1, "TWO_STOPS": 2}.get(r.get("paradas", "ANY"))

    def trecho(data, de, para):
        t = _pb_bytes(2, data.encode()) + _pb_bytes(13, _pb_bytes(2, de.encode())) \
            + _pb_bytes(14, _pb_bytes(2, para.encode()))
        return t + (_pb_int(5, paradas) if paradas is not None else b"")

    origem, destino = r["origem"].upper(), r["destino"].upper()
    info = _pb_bytes(3, trecho(data_ida, origem, destino))
    if r.get("volta"):
        info += _pb_bytes(3, trecho(r["volta"], destino, origem))
    info += _pb_int(8, 1) * max(1, int(r.get("adultos", 1)))
    info += _pb_int(9, {"ECONOMY": 1, "PREMIUM_ECONOMY": 2, "BUSINESS": 3, "FIRST": 4}.get(r.get("classe", "ECONOMY"), 1))
    info += _pb_int(19, 1 if r.get("volta") else 2)
    import base64
    return "https://www.google.com/travel/flights/search?" + urllib.parse.urlencode(
        {"tfs": base64.b64encode(info).decode(), "hl": "pt-BR", "curr": "BRL"})


# ---------------------------------------------------------------- busca

def buscar(r, data_ida):
    """Retorna (opcoes_ordenadas_por_preco, moeda) para uma data de ida."""
    from fli.models import (Airport, FlightSearchFilters, FlightSegment, MaxStops,
                            PassengerInfo, SeatType, TripType)
    from search_utils import search_with_currency

    classes = {"ECONOMY": SeatType.ECONOMY, "PREMIUM_ECONOMY": SeatType.PREMIUM_ECONOMY,
               "BUSINESS": SeatType.BUSINESS, "FIRST": SeatType.FIRST}
    paradas = {"ANY": MaxStops.ANY, "NON_STOP": MaxStops.NON_STOP,
               "ONE_STOP": MaxStops.ONE_STOP_OR_FEWER, "TWO_STOPS": MaxStops.TWO_OR_FEWER_STOPS}

    origem, destino = Airport[r["origem"].upper()], Airport[r["destino"].upper()]
    segmentos = [FlightSegment(departure_airport=[[origem, 0]], arrival_airport=[[destino, 0]],
                               travel_date=data_ida)]
    tipo = TripType.ONE_WAY
    if r.get("volta"):
        segmentos.append(FlightSegment(departure_airport=[[destino, 0]], arrival_airport=[[origem, 0]],
                                       travel_date=r["volta"]))
        tipo = TripType.ROUND_TRIP

    filtros = FlightSearchFilters(
        trip_type=tipo,
        passenger_info=PassengerInfo(adults=int(r.get("adultos", 1))),
        flight_segments=segmentos,
        seat_type=classes.get(r.get("classe", "ECONOMY"), SeatType.ECONOMY),
        stops=paradas.get(r.get("paradas", "ANY"), MaxStops.ANY),
    )
    resultados, cod_moeda = search_with_currency(filtros, top_n=10)
    if not resultados:
        return [], cod_moeda

    adultos = max(1, int(r.get("adultos", 1)))
    opcoes, vistos = [], set()
    for voo_ou_par, token in resultados:
        ida, volta = (voo_ou_par if isinstance(voo_ou_par, tuple) else (voo_ou_par, None))
        if not ida.legs:
            continue
        preco = volta.price if volta is not None else ida.price
        if not preco:  # o Google às vezes lista voos sem preço
            continue
        primeira, ultima = ida.legs[0], ida.legs[-1]
        voos = " + ".join(f"{p.airline.name} {p.flight_number}" for p in ida.legs)
        if (voos, preco) in vistos:
            continue
        vistos.add((voos, preco))
        chegada = ultima.arrival_datetime
        saida = primeira.departure_datetime
        dias_depois = (chegada.date() - saida.date()).days if chegada and saida else 0
        escalas = [getattr(l, "city", None) or l.airport.name for l in (ida.layovers or [])]
        opcoes.append({
            "preco": round(preco, 2),
            "por_pessoa": round(preco / adultos, 2),
            "data_ida": data_ida,
            "cia": primeira.airline.name,
            "cia_nome": primeira.airline.value,
            "voo": primeira.flight_number,
            "voos": voos,
            "sai": saida.strftime("%H:%M") if saida else "?",
            "chega": chegada.strftime("%H:%M") if chegada else "?",
            "dias_depois": dias_depois,
            "paradas": ida.stops,
            "escalas": escalas,
            "duracao": ida.duration,
            "conta_propria": any(getattr(v, "self_transfer", None) for v in (ida, volta)),
        })
    opcoes.sort(key=lambda o: (o["preco"], o["duracao"] or 0))
    return opcoes, cod_moeda


# ---------------------------------------------------------------- envio

def alertar(titulo, texto, cfg_alertas, html_telegram=None):
    log(f"ALERTA: {titulo} | {texto}")
    if cfg_alertas.get("notificacao_mac", True):
        notificar_desktop(titulo, texto)
    tg = cfg_alertas.get("telegram") or {}
    enviar_para_todos(tg, html_telegram or f"✈️ <b>{html.escape(titulo)}</b>\n{html.escape(texto)}")


def destinatarios(tg):
    """Lista de chats que recebem as mensagens (aceita o formato antigo com um só chat_id)."""
    lista = list(tg.get("destinatarios") or [])
    if tg.get("chat_id") and not any(d["chat_id"] == str(tg["chat_id"]) for d in lista):
        lista.insert(0, {"chat_id": str(tg["chat_id"]), "nome": "Você"})
    return lista


def enviar_para_todos(tg, texto_html):
    if not (tg.get("ativo") and tg.get("bot_token")):
        return False
    ok = False
    for d in destinatarios(tg):
        ok = enviar_telegram(tg["bot_token"], d["chat_id"], texto_html) or ok
    return ok


def notificar_desktop(titulo, texto):
    try:
        if sys.platform == "darwin":
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
            script = f'display notification "{esc(texto)}" with title "{esc(titulo)}" sound name "Glass"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=15)
        elif sys.platform.startswith("linux") and shutil.which("notify-send"):
            subprocess.run(["notify-send", titulo, texto], check=False, timeout=15)
        elif sys.platform == "win32":
            ps = ("Add-Type -AssemblyName System.Windows.Forms;"
                  "$n=New-Object System.Windows.Forms.NotifyIcon;"
                  "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
                  f"$n.ShowBalloonTip(15000,'{titulo.replace(chr(39), '')}','{texto.replace(chr(39), '')}','Info');"
                  "Start-Sleep -s 16;$n.Dispose()")
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        log(f"Falha na notificação do sistema: {e}")


def enviar_telegram(token, chat_id, texto_html):
    """Envia em HTML; se passar do limite do Telegram, divide nas linhas de separação."""
    import re
    visivel = lambda s: len(html.unescape(re.sub(r"<[^>]+>", "", s)))  # o limite conta só o texto visível
    partes, atual = [], ""
    blocos = texto_html.split("\n" + SEPARADOR)
    blocos = blocos[:1] + [SEPARADOR + b for b in blocos[1:]]
    for bloco in blocos:
        bloco = bloco.strip("\n")
        if atual and visivel(atual) + visivel(bloco) > 3800:
            partes.append(atual)
            atual = ""
        atual += ("\n\n" if atual else "") + bloco
    partes.append(atual)
    ok = True
    for parte in partes:
        try:
            dados = urllib.parse.urlencode({"chat_id": chat_id, "text": parte, "parse_mode": "HTML",
                                            "disable_web_page_preview": "true"}).encode()
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=dados)
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status != 200:
                    ok = False
                    log(f"Telegram respondeu {resp.status}")
        except urllib.error.HTTPError as e:
            ok = False
            log(f"Falha ao enviar Telegram: {e} {e.read()[:300]!r}")
        except Exception as e:
            ok = False
            log(f"Falha ao enviar Telegram: {type(e).__name__}")
    return ok


# ---------------------------------------------------------------- mensagens

def texto_voo(o):
    """Uma linha descrevendo horário, paradas e duração."""
    chegada = o["chega"] + (f" (+{o['dias_depois']} dia)" if o.get("dias_depois") else "")
    if o["paradas"] == 0:
        paradas = "voo direto"
    else:
        via = f" via {', '.join(o['escalas'])}" if o.get("escalas") else ""
        paradas = f"{o['paradas']} parada{'s' if o['paradas'] > 1 else ''}{via}"
    return f"sai {o['sai']} → chega {chegada} · {paradas} · {duracao(o.get('duracao'))}"


SEPARADOR = "━━━━━━━━━━━━━━"
MEDALHAS = ["🥇", "🥈", "🥉"]


def nome_cidade(r, lado):
    return r.get(f"cidade_{lado}") or r["origem" if lado == "origem" else "destino"]


def linha_paradas(o):
    if o["paradas"] == 0:
        return "direto"
    return f"{o['paradas']} parada{'s' if o['paradas'] > 1 else ''}"


def cartao(posicao, o, r, cod="BRL"):
    """Bloco curto de uma passagem: preço, rota/dia, horário e link."""
    e = html.escape
    adultos = max(1, int(r.get("adultos", 1)))
    alvo = r.get("preco_alvo")
    selo = " ✅" if alvo and o["preco"] <= alvo else ""
    chegada = o["chega"] + (" (+1)" if o.get("dias_depois") else "")
    cia = SITES_CIAS.get(o["cia"], (o["cia_nome"], None))[0]
    return (f"{posicao} <b>{moeda(o['por_pessoa'], cod)}/pessoa</b>{selo}\n"
            f"{e(nome_cidade(r, 'origem'))} → {e(nome_cidade(r, 'destino'))} · {dia_br(o['data_ida'])}\n"
            f"{o['sai']} → {chegada} · {linha_paradas(o)} · {e(cia)}\n"
            f'<a href="{e(link_google_flights(r, o["data_ida"]))}">Ver no Google Voos</a>')


MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]
CORES_GRUPO = ["🟦", "🟩", "🟨", "🟪", "🟧"]
LINHA = "━━━━━━━━━━━━━━━━"


def periodo(r):
    """Datas da rota em texto curto: "03 a 05 de janeiro", "28/12 a 03/01" ou "05 de janeiro"."""
    ini = date.fromisoformat(r["ida"])
    fim = date.fromisoformat(r.get("ida_ate") or r["ida"])
    if fim == ini:
        texto = f"{ini:%d} de {MESES[ini.month - 1]}"
    elif (ini.year, ini.month) == (fim.year, fim.month):
        texto = f"{ini:%d} a {fim:%d} de {MESES[ini.month - 1]}"
    else:
        texto = f"{ini:%d/%m} a {fim:%d/%m}"
    if r.get("volta"):
        texto += f" · volta {date.fromisoformat(r['volta']):%d/%m}"
    return texto


def opcoes_da_rota(r, hist):
    """Opções da última checagem da rota, da mais barata para a mais cara, sem repetir o mesmo voo."""
    reg = hist.get(chave_rota(r)) or {}
    ops = [o for lista in ((reg.get("ultima") or {}).get("por_dia") or {}).values() for o in lista]
    ops.sort(key=lambda o: (o["por_pessoa"], o.get("duracao") or 0))
    vistos, saida = set(), []
    for o in ops:
        if (o["data_ida"], o["sai"]) not in vistos:
            vistos.add((o["data_ida"], o["sai"]))
            saida.append(o)
    return saida


def valores(o, r):
    """"R$ 1.722 por pessoa · R$ 3.444 para 2" (só o primeiro quando é 1 passageiro)."""
    adultos = max(1, int(r.get("adultos", 1)))
    if adultos == 1:
        return f"{moeda(o['preco'])}"
    return f"{moeda(o['por_pessoa'])} por pessoa · {moeda(o['preco'])} para {adultos}"


def linha_opcao(marca, o, r):
    """Duas linhas por passagem: valores (link para o Google Voos) e detalhes do voo."""
    e = html.escape
    alvo = r.get("preco_alvo")
    selo = " ✅" if alvo and o["preco"] <= alvo else ""
    cia = SITES_CIAS.get(o["cia"], (o["cia_nome"], None))[0]
    preco = f'<a href="{e(link_google_flights(r, o["data_ida"]))}"><b>{valores(o, r)}</b></a>'
    return (f"{marca} {preco}{selo}\n"
            f"      {dia_br(o['data_ida'])} · {o['sai']} · {linha_paradas(o)} · "
            f"{duracao(o.get('duracao'))} · {e(cia)}")


def mensagem_resumo(cfg, hist):
    """Resumo em blocos: uma mensagem por grupo de datas e, dentro dela, um bloco por rota
    com as 3 passagens mais baratas. Rotas com as mesmas datas e o mesmo destino formam um grupo.
    Retorna a lista de mensagens (HTML do Telegram)."""
    e = html.escape
    rotas = cfg.get("rotas", [])
    grupos = {}
    for r in rotas:
        grupos.setdefault((r["destino"], r["ida"], r.get("ida_ate"), r.get("volta")), []).append(r)

    mensagens = []
    for n, rotas_grupo in enumerate(grupos.values()):
        r0 = rotas_grupo[0]
        titulo = periodo(r0)
        if len(grupos) > 1:
            titulo = f"GRUPO {n + 1} · {titulo}"
        partes = [f"{CORES_GRUPO[n % len(CORES_GRUPO)]} <b>{e(titulo)}</b>\n{LINHA}"]
        todas = []
        for r in rotas_grupo:
            ops = opcoes_da_rota(r, hist)
            todas += [(o, r) for o in ops]
            cabeca = f"📍 <b>{e(nome_cidade(r, 'origem').upper())} → {e(nome_cidade(r, 'destino').upper())}</b>"
            linhas = [linha_opcao(MEDALHAS[i], o, r) for i, o in enumerate(ops[:3])]
            partes.append("\n".join([cabeca] + (linhas or ["Sem preço nesta checagem."])))
        todas.sort(key=lambda t: (t[0]["por_pessoa"], t[0].get("duracao") or 0))
        if todas:
            fim = [LINHA]
            o, r = todas[0]
            fim.append(f"💰 <b>Mais barato:</b> {e(nome_cidade(r, 'origem'))} · {dia_br(o['data_ida'])}\n"
                       f"      {valores(o, r)}")
            direto = next(((o, r) for o, r in todas if o["paradas"] == 0), None)
            if direto:
                o, r = direto
                fim.append(f"✈️ <b>Direto mais barato:</b> {e(nome_cidade(r, 'origem'))} · "
                           f"{dia_br(o['data_ida'])} {o['sai']}\n      {valores(o, r)}")
            partes.append("\n".join(fim))
        mensagens.append("\n\n".join(partes))

    r0 = rotas[0] if rotas else {}
    adultos = max(1, int(r0.get("adultos", 1)))
    destinos = {nome_cidade(r, "destino") for r in rotas}
    topo = "✈️ <b>PASSAGENS" + (f" PARA {e(destinos.pop().upper())}" if len(destinos) == 1 else "") + "</b>\n"
    topo += (f"{adultos} adulto{'s' if adultos > 1 else ''} · "
             f"{CLASSES_PT.get(r0.get('classe', 'ECONOMY'), 'Econômica').lower()} · "
             f"{'ida e volta' if r0.get('volta') else 'só ida'}\n")
    alvo = r0.get("preco_alvo")
    if alvo:
        topo += f"🎯 Meta: {moeda(alvo / adultos)}/pessoa\n"
    topo += "Toque no preço para abrir no Google Voos"
    if not mensagens:
        return [topo + "\n\nNenhuma rota configurada."]
    mensagens[0] = topo + "\n\n" + mensagens[0]
    horas = cfg.get("horas_entre_checagens", 3)
    mensagens[-1] += f"\n\n<i>{datetime.now():%d/%m %H:%M} · próxima checagem em {horas}h</i>"
    return mensagens


def mensagem_alerta(r, reg, motivos, cfg_alertas):
    o = (reg.get("ultima") or {}).get("melhor")
    titulo = "🚨 <b>Baixou!</b>"
    if r.get("preco_alvo") and o and o["preco"] <= r["preco_alvo"]:
        titulo = "🚨 <b>Abaixo da sua meta!</b>"
    motivo = html.escape(motivos[0]) if motivos else ""
    return f"{titulo}\n{motivo}\n\n" + cartao("✈️", o, r)


# ---------------------------------------------------------------- execução


def checar_rota(r, hist, cfg_alertas):
    chave = chave_rota(r)
    nome = r.get("nome") or chave
    reg = hist.setdefault(chave, {"nome": nome, "historico": [], "menor": None, "ultimo_alerta": None})
    reg["nome"] = nome

    datas = list(datas_ida(r))
    if not datas:
        log(f"{nome}: todas as datas de ida já passaram, rota ignorada.")
        return None

    por_dia, melhor, cod_moeda = {}, None, "BRL"
    for i, d in enumerate(datas):
        if i:
            time.sleep(PAUSA_ENTRE_BUSCAS)
        opcoes, moeda_busca = [], cod_moeda
        for tentativa in range(3):  # o Google às vezes devolve vazio; tenta de novo
            try:
                opcoes, moeda_busca = buscar(r, d)
            except Exception as e:
                log(f"{nome} ({d}): erro na busca: {e}")
            if opcoes:
                break
            time.sleep(PAUSA_ENTRE_BUSCAS)
        por_dia[d] = opcoes[:OPCOES_POR_DIA]
        direto = next((o for o in opcoes if o["paradas"] == 0), None)
        if direto and direto not in por_dia[d]:  # guarda o direto mais barato para o resumo
            por_dia[d].append(direto)
        chave_ordem = lambda o: (o["preco"], o["duracao"] or 0)  # empate: o voo mais curto
        if opcoes and (melhor is None or chave_ordem(opcoes[0]) < chave_ordem(melhor)):
            melhor, cod_moeda = opcoes[0], moeda_busca

    if melhor is None:
        log(f"{nome}: nenhum resultado nesta checagem.")
        return None

    preco = melhor["preco"]
    anterior = reg["historico"][-1]["preco"] if reg["historico"] else None
    menor = reg["menor"]["preco"] if reg["menor"] else None
    agora = datetime.now().isoformat(timespec="seconds")

    reg["historico"].append({"quando": agora, "preco": preco, "moeda": cod_moeda,
                             **{k: melhor[k] for k in ("data_ida", "cia", "voo", "sai", "paradas")},
                             "link": link_google_flights(r, melhor["data_ida"])})
    reg["historico"] = reg["historico"][-500:]
    reg["ultima"] = {"quando": agora, "moeda": cod_moeda, "melhor": melhor, "por_dia": por_dia}
    if menor is None or preco < menor:
        reg["menor"] = {"preco": preco, "moeda": cod_moeda, "quando": agora, "data_ida": melhor["data_ida"]}

    variacao = f" ({(preco - anterior) / anterior * 100:+.1f}% vs última checagem)" if anterior else ""
    detalhe = (f"{moeda(preco, cod_moeda)} total ({moeda(melhor['por_pessoa'], cod_moeda)}/pessoa) — "
               f"{melhor['voos']}, {dia_br(melhor['data_ida'])}, {texto_voo(melhor)}")
    log(f"{nome}: {detalhe}{variacao}")

    # Decide se avisa (sem repetir o mesmo aviso a cada checagem)
    adultos = max(1, int(r.get("adultos", 1)))
    motivos = []
    alvo = r.get("preco_alvo")
    ja_avisado = reg["ultimo_alerta"]
    if alvo and preco <= alvo and (ja_avisado is None or preco < ja_avisado):
        motivos.append(f"Abaixo da meta de {moeda(alvo / adultos, cod_moeda)}/pessoa")
    limite = float(cfg_alertas.get("queda_minima_percentual", 5))
    if anterior and (anterior - preco) / anterior * 100 >= limite:
        motivos.append(f"Caiu {(anterior - preco) / anterior * 100:.1f}% desde a última checagem "
                       f"(era {moeda(anterior / adultos, cod_moeda)}/pessoa)")
    if motivos:
        if menor is not None and preco < menor:
            motivos.append("Menor preço já visto nesta rota")
        texto = f"{detalhe}. {'; '.join(motivos)}.\n{link_google_flights(r, melhor['data_ida'])}"
        alertar(f"Passagem mais barata: {nome}", texto, cfg_alertas,
                html_telegram=mensagem_alerta(r, reg, motivos, cfg_alertas))
        reg["ultimo_alerta"] = preco
    elif ja_avisado is not None and alvo and preco > alvo:
        reg["ultimo_alerta"] = None  # voltou a subir: o próximo mergulho abaixo da meta avisa de novo
    return reg


def escrever_relatorio(cfg, hist):
    linhas = [f"Vigia de passagens — atualizado em {datetime.now():%d/%m/%Y %H:%M}", ""]
    for r in cfg.get("rotas", []):
        reg = hist.get(chave_rota(r))
        if not reg or not reg["historico"]:
            continue
        u = reg["historico"][-1]
        m = reg["menor"]
        adultos = max(1, int(r.get("adultos", 1)))
        linhas.append(reg["nome"])
        linhas.append(f"  agora : {moeda(u['preco'], u['moeda'])} total, {moeda(u['preco'] / adultos, u['moeda'])}/pessoa"
                      f"  ({u['cia']} {u['voo']}, ida {u['data_ida']}, {u['quando']})")
        if m:
            linhas.append(f"  menor : {moeda(m['preco'], m['moeda'])} total  (ida {m['data_ida']}, visto em {m['quando']})")
        for d, ops in sorted(((reg.get("ultima") or {}).get("por_dia") or {}).items()):
            if ops:
                linhas.append(f"  {dia_br(d)}: " + " | ".join(
                    f"{moeda(o['por_pessoa'])}/p {o['voos']} {o['sai']}" for o in ops))
        linhas.append(f"  checagens: {len(reg['historico'])}")
        if u.get("link"):
            linhas.append(f"  {u['link']}")
        linhas.append("")
    texto = "\n".join(linhas)
    with open(RELATORIO, "w", encoding="utf-8") as f:
        f.write(texto)
    return texto


def configurar_telegram(cfg, hist):
    tg = cfg.setdefault("alertas", {}).setdefault("telegram", {})
    token = (tg.get("bot_token") or "").strip()
    if not token:
        sys.exit("Cole o token do bot em config.json -> alertas -> telegram -> bot_token e rode de novo.")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20) as resp:
            dados = json.load(resp)
    except Exception as e:
        sys.exit(f"Não consegui falar com o Telegram (token certo?): {type(e).__name__}")
    chats = [u.get("message", {}).get("chat", {}).get("id") for u in dados.get("result", [])]
    chats = [c for c in chats if c]
    if not chats:
        sys.exit("Nenhuma mensagem encontrada. Abra o seu bot no Telegram, mande /start e rode de novo.")
    tg.update({"chat_id": str(chats[-1]), "ativo": True})
    tg.setdefault("enviar_resumo", True)
    salvar_json(CONFIG, cfg)
    enviar_telegram(token, tg["chat_id"], "✅ <b>Vigia de passagens conectado!</b> Você vai receber os valores aqui.")
    for msg in mensagem_resumo(cfg, hist):
        enviar_telegram(token, tg["chat_id"], msg)
    print(f"Telegram configurado (chat {tg['chat_id']}). Mensagens enviadas.")


def enviar_resumo(cfg, hist):
    tg = cfg.get("alertas", {}).get("telegram") or {}
    return all([enviar_para_todos(tg, msg) for msg in mensagem_resumo(cfg, hist)])


def _conversas_recentes(token):
    """Chats privados que mandaram mensagem ao bot recentemente: {chat_id: nome}."""
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20) as resp:
            dados = json.load(resp)
    except Exception as e:
        sys.exit(f"Não consegui falar com o Telegram: {type(e).__name__}")
    vistos = {}
    for u in dados.get("result", []):
        chat = (u.get("message") or {}).get("chat") or {}
        if chat.get("id"):
            nome = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or chat.get("title") or "?"
            if chat.get("username"):
                nome += f" (@{chat['username']})"
            vistos[str(chat["id"])] = nome
    return vistos


def gerenciar_pessoas(cfg, hist, adicionar=None, remover=None):
    tg = cfg.setdefault("alertas", {}).setdefault("telegram", {})
    token = (tg.get("bot_token") or "").strip()
    if not token:
        sys.exit("Configure o bot primeiro (bot_token em config.json).")
    lista = destinatarios(tg)
    cadastrados = {d["chat_id"] for d in lista}

    if remover:
        nova = [d for d in lista if d["chat_id"] != remover and d["nome"].lower() != remover.lower()]
        if len(nova) == len(lista):
            sys.exit(f"Ninguém encontrado com '{remover}'.")
        tg["destinatarios"], tg["chat_id"] = nova, ""
        salvar_json(CONFIG, cfg)
        print(f"Removido. Agora recebem: {', '.join(d['nome'] for d in nova) or 'ninguém'}")
        return

    if adicionar:
        novos = _conversas_recentes(token)
        if adicionar not in novos:
            sys.exit("Esse chat não mandou mensagem ao bot recentemente. Peça para mandar /start de novo.")
        if adicionar in cadastrados:
            sys.exit(f"{novos[adicionar]} já recebe as mensagens.")
        lista.append({"chat_id": adicionar, "nome": novos[adicionar]})
        tg["destinatarios"], tg["chat_id"] = lista, ""
        salvar_json(CONFIG, cfg)
        enviar_telegram(token, adicionar, "✅ <b>Você foi adicionado ao vigia de passagens!</b>\n"
                                          "Vai receber o ranking dos preços e os alertas aqui.")
        for msg in mensagem_resumo(cfg, hist):
            enviar_telegram(token, adicionar, msg)
        print(f"Adicionado: {novos[adicionar]}. Mensagens de boas-vindas enviadas.")
        return

    print("Recebem as mensagens hoje:")
    for d in lista:
        print(f"  • {d['nome']}  [{d['chat_id']}]")
    pendentes = {cid: n for cid, n in _conversas_recentes(token).items() if cid not in cadastrados}
    if pendentes:
        print("\nMandaram /start mas ainda NÃO recebem (adicione com --adicionar-pessoa ID):")
        for cid, n in pendentes.items():
            print(f"  • {n}  [{cid}]")
    else:
        print("\nNinguém novo mandou mensagem ao bot nas últimas 24h.")


def main():
    p = argparse.ArgumentParser(description="Vigia de passagens aéreas")
    p.add_argument("--teste-alerta", action="store_true", help="envia um alerta de teste e sai")
    p.add_argument("--status", action="store_true", help="mostra o relatório atual e sai")
    p.add_argument("--configurar-telegram", action="store_true", help="descobre o chat do Telegram e envia um teste")
    p.add_argument("--enviar-resumo", action="store_true", help="envia o resumo atual para o Telegram e sai")
    p.add_argument("--pessoas", action="store_true", help="lista quem recebe e quem mandou /start ao bot")
    p.add_argument("--adicionar-pessoa", metavar="ID", help="passa a enviar as mensagens para esse chat")
    p.add_argument("--remover-pessoa", metavar="ID_OU_NOME", help="para de enviar para esse chat")
    a = p.parse_args()

    cfg = ler_json(CONFIG, None)
    if cfg is None:
        sys.exit("Não achei config.json. Copie config.exemplo.json para config.json e preencha suas rotas.")
    cfg_alertas = cfg.get("alertas", {})
    hist = ler_json(HISTORICO, {})

    if a.teste_alerta:
        alertar("Vigia de passagens: teste", "Se você está vendo isto, os alertas funcionam.", cfg_alertas)
        return
    if a.configurar_telegram:
        configurar_telegram(cfg, hist)
        return
    if a.pessoas or a.adicionar_pessoa or a.remover_pessoa:
        gerenciar_pessoas(cfg, hist, adicionar=a.adicionar_pessoa, remover=a.remover_pessoa)
        return
    if a.status:
        print(escrever_relatorio(cfg, hist))
        return
    if a.enviar_resumo:
        print("Resumo enviado." if enviar_resumo(cfg, hist) else "Telegram não configurado ou falhou (veja data/vigia.log).")
        return

    log(f"Iniciando checagem de {len(cfg.get('rotas', []))} rota(s)")
    for r in cfg.get("rotas", []):
        try:
            checar_rota(r, hist, cfg_alertas)
        except Exception as e:
            log(f"Erro na rota {r.get('nome')}: {e}")
        salvar_json(HISTORICO, hist)
    escrever_relatorio(cfg, hist)
    if (cfg_alertas.get("telegram") or {}).get("enviar_resumo"):
        enviar_resumo(cfg, hist)
    log("Checagem concluída")


if __name__ == "__main__":
    main()
