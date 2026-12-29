#!/usr/bin/env python3
"""Lê a programação nos sites dos exibidores e grava data/programacao.json.

Fontes: Grupo Estação, Cinesystem, Kinoplex e Cinemark (só o município do Rio).
Usa apenas a biblioteca padrão do Python.

Se uma fonte falhar, as sessões futuras já conhecidas dela são mantidas e a
falha aparece no rodapé do site. Se todas falharem, o robô termina com erro,
e o GitHub avisa por e-mail.
"""
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

SAIDA = Path(__file__).resolve().parent.parent / "data" / "programacao.json"
RIO = timezone(timedelta(hours=-3))
DIAS = 7
PAUSA = 1.0  # segundos entre pedidos, para não pesar nos sites
REPO = os.environ.get("GITHUB_REPOSITORY", "")
AGENTE = "CinemasRioBot/1.0" + (f" (+https://github.com/{REPO})" if REPO else "")

_robots = {}


def pedir(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(pedido, timeout=30) as resposta:
        return resposta.read().decode("utf-8", "replace")


def baixar(url):
    """Baixa uma página, respeitando o robots.txt do site."""
    partes = urlsplit(url)
    raiz = f"{partes.scheme}://{partes.netloc}"
    if raiz not in _robots:
        regras = urllib.robotparser.RobotFileParser()
        try:
            regras.parse(pedir(raiz + "/robots.txt").splitlines())
        except urllib.error.HTTPError as erro:
            if not 400 <= erro.code < 500:
                raise
            regras.parse([])  # sem robots.txt acessível: leitura permitida (RFC 9309)
        _robots[raiz] = regras
    if not _robots[raiz].can_fetch(AGENTE, url):
        raise PermissionError(f"robots.txt não permite ler {url}")
    time.sleep(PAUSA)
    return pedir(url)


def arrumar_titulo(texto):
    """'Verão Da Lata' vira 'Verão da Lata'."""
    texto = re.sub(r"\s+", " ", html.unescape(texto)).strip().replace(" – ", " - ")
    return re.sub(r"(?<=[^\s:\-] )(D[aeo]s?|Em|N[ao]s?|E)(?= )",
                  lambda m: m.group().lower(), texto)


def tirar_caixa_alta(texto):
    """'NOSSO LAR 3 - VIDA ETERNA' vira 'Nosso Lar 3 - Vida Eterna'."""
    if texto != texto.upper():
        return texto
    return re.sub(r"[^\W\d_]+", lambda m: m.group() if len(m.group()) > 1
                  and not re.search("[AEIOUÁÉÍÓÚÂÊÔÃÕÀYÜ]", m.group())
                  else m.group().capitalize(), texto)


NUMEROS = {"um": "1", "dois": "2", "tres": "3", "quatro": "4", "cinco": "5"}


def chave_titulo(texto):
    """Forma simplificada do título, para reconhecer o mesmo filme em redes diferentes."""
    texto = re.sub(r"\((?:re\b|relan)[^)]*\)", " ", texto, flags=re.I)
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    palavras = re.findall(r"[a-z0-9]+", texto)
    # numeral por extenso só conta como número depois de "parte"
    return " ".join(NUMEROS.get(x, x) if i and palavras[i - 1] == "parte" else x
                    for i, x in enumerate(palavras))


def idade(texto):
    texto = str(texto or "").strip()
    return f"{texto} anos" if texto.isdigit() and texto != "0" else "Livre" if texto in ("L", "0") else texto


def hora_valida(texto):
    m = re.fullmatch(r"\s*(\d{1,2})[:hH](\d{2})\s*", texto or "")
    return f"{int(m[1]):02d}:{m[2]}" if m and int(m[1]) < 24 and int(m[2]) < 60 else None


# ---------------------------------------------------------------- Cinesystem

CS = "https://www.cinesystem.com.br"


def bairro_cinesystem(endereco):
    antes = endereco.split(" - Rio de Janeiro")[0]
    return arrumar_titulo(antes.rsplit(",", 1)[-1])


def ler_programacao_cinesystem(dados, cinema, data, filmes):
    sessoes = []
    for item in dados:
        filme = item.get("filme") or {}
        if not filme.get("id") or "fuga" in (filme.get("genero") or "").lower():
            continue  # salas de escape não são filmes
        sala = item.get("sala") or {}
        tipo = sala.get("tipo") or ""
        fid = str(filme["id"])
        horas = [hora_valida(h.get("horario")) for h in item.get("horarios") or []]
        horas = [h for h in horas if h]
        if horas:
            filmes[fid] = {
                "titulo": arrumar_titulo(filme["titulo"]),
                "genero": filme.get("genero") or "",
                "duracao": filme.get("duracao") or 0,
                "idade": filme.get("classificacaoIndicativa") or "",
            }
        for hora in horas:
            sessoes.append({
                "cinema": cinema, "data": data, "hora": hora, "filme": fid,
                "sala": str(sala.get("id") or ""),
                "tipo": "" if tipo == "Convencional" else tipo,
                "formato": "" if item.get("formato") == "2D" else item.get("formato") or "",
                "audio": item.get("legenda") or "",
            })
    return sessoes


def cinesystem(hoje):
    cinemas, filmes, sessoes = [], {}, []
    for c in json.loads(baixar(f"{CS}/site-api/cinemas/?cidade=2")):
        cid = f"cinesystem-{c['id']}"
        cinemas.append({
            "id": cid, "fonte": "cinesystem", "nome": f"Cinesystem {c['nome']}",
            "bairro": bairro_cinesystem(c["endereco"]),
            "url": f"{CS}/cinemas/{c['nome_amigavel']}/{c['id']}",
        })
        for n in range(DIAS):
            dia = hoje + timedelta(days=n)
            try:
                dados = json.loads(baixar(
                    f"{CS}/site-api/programacao/?cine={c['id']}&data={dia:%Y%m%d}"))
            except urllib.error.HTTPError as erro:
                if erro.code == 400:  # resposta do site para dia sem programação
                    continue
                raise
            if isinstance(dados, list):
                sessoes += ler_programacao_cinesystem(dados, cid, dia.isoformat(), filmes)
    return cinemas, filmes, sessoes


# ------------------------------------------------------------- Grupo Estação

GE = "https://grupoestacao.com.br"
ESTACAO = [
    (34, "Estação Claro Rio", "Botafogo", "estacao-claro-rio"),
    (506, "Estação Claro Gávea", "Gávea", "estacao-claro-gavea"),
    (33, "Estação Claro Botafogo", "Botafogo", "estacao-claro-botafogo"),
]


def ler_pagina_estacao(pagina, cinema, data, filmes):
    sessoes = []
    pagina = re.sub(r"<!--.*?-->", "", pagina, flags=re.S)
    pedacos = re.split(r'<div class="[^"]*\bfilme(\d+)"[^>]*>', pagina)
    for fid, bloco in zip(pedacos[1::2], pedacos[2::2]):
        titulo = re.search(r"<h2[^>]*>(.*?)</h2>", bloco, re.S)
        if not titulo:
            continue
        salas = re.findall(
            r'<span class=.rooms.>\s*<span>(.*?)</span>(.*?)</span>', bloco, re.S)
        for nome_sala, links in salas:
            numero = re.sub(r"\D", "", nome_sala).lstrip("0")
            for texto in re.findall(r"<a\b[^>]*>(.*?)</a>", links, re.S):
                hora = hora_valida(re.sub(r"<[^>]+>", "", texto))
                if not hora:
                    continue
                filmes[fid] = {
                    "titulo": arrumar_titulo(re.sub(r"<[^>]+>", "", titulo[1])),
                    "genero": "", "duracao": 0, "idade": "",
                }
                sessoes.append({
                    "cinema": cinema, "data": data, "hora": hora, "filme": fid,
                    "sala": numero, "tipo": "", "formato": "", "audio": "",
                })
    return sessoes


def estacao(hoje):
    cinemas, filmes, sessoes = [], {}, []
    for numero, nome, bairro, caminho in ESTACAO:
        cid = f"estacao-{numero}"
        cinemas.append({"id": cid, "fonte": "estacao", "nome": nome,
                        "bairro": bairro, "url": f"{GE}/cinemas/{caminho}/"})
        for n in range(DIAS):
            dia = (hoje + timedelta(days=n)).isoformat()
            pagina = baixar(f"{GE}/em-cartaz/?cinema={numero}&data={dia}&movie=")
            sessoes += ler_pagina_estacao(pagina, cid, dia, filmes)
    return cinemas, filmes, sessoes


# ----------------------------------------------------------------- Kinoplex

KX = "https://www.kinoplex.com.br"
KINOPLEX = [  # número no site, nome, bairro, outros termos de busca
    (45, "Cine Odeon", "Centro", "Cinelândia"),
    (34, "CineCarioca Méier", "Méier", ""),
    (25, "Kinoplex Fashion Mall", "São Conrado", ""),
    (52, "Kinoplex Leblon (rua)", "Leblon", "Cinema Leblon"),
    (30, "Kinoplex Shopping Leblon", "Leblon", ""),
    (38, "Kinoplex Madureira", "Madureira", ""),
    (32, "Kinoplex Nova América", "Del Castilho", ""),
    (47, "Kinoplex RioSul", "Botafogo", "Rio Sul"),
    (16, "Kinoplex São Luiz", "Catete", "Laranjeiras Flamengo Largo do Machado"),
    (5, "Kinoplex Shopping Boulevard", "Vila Isabel", ""),
    (17, "Kinoplex Tijuca", "Tijuca", ""),
    (44, "Kinoplex Via Parque", "Barra da Tijuca", ""),
    (27, "Kinoplex West Shopping", "Campo Grande", ""),
    (36, "UCI Kinoplex NorteShopping", "Cachambi", "Norte Shopping"),
]
KX_TIPOS = {"KINOEVOLUTION": "Kinoevolution", "PLATINUM": "Platinum", "SA": "Sessão azul"}


def ler_pagina_kinoplex(pagina, cinema, data, filmes):
    sessoes = []
    pagina = re.sub(r"<!--.*?-->", "", pagina, flags=re.S)
    for bloco in pagina.split("productsEcommerce.push(")[1:]:
        fid = re.search(r"\bid\s*:\s*[\"'](\d+)[\"']", bloco)
        nome = re.search(r"class=.movie-title-carousel.>\s*<a\b[^>]*>(.*?)</a>", bloco, re.S)
        if not fid or not nome:
            continue
        genero = re.search(r'\bcategory\s*:\s*"([^"]*)"', bloco)
        faixa = re.search(r"class=.label classificacao[^>]*>\s*(\w+)", bloco)
        for sala in bloco.split("programacao-sala")[1:]:
            numero = re.search(r"numero-sala.>\D*(\d+)", sala)
            marcas = [m.strip() for m in
                      re.findall(r"<span class=.label[^>]*>([^<]*)</span>", sala)]
            horas = re.findall(
                r"<li class=.(?:horario )?horario-sessao(?: hidden-xs)?.>\s*<span[^>]*>([^<]*)</span>",
                sala)
            for hora in filter(None, map(hora_valida, horas)):
                filmes[fid[1]] = {
                    "titulo": arrumar_titulo(tirar_caixa_alta(html.unescape(nome[1]))),
                    "genero": html.unescape(genero[1]).capitalize() if genero else "",
                    "duracao": 0, "idade": idade(faixa[1] if faixa else ""),
                }
                sessoes.append({
                    "cinema": cinema, "data": data, "hora": hora, "filme": fid[1],
                    "sala": numero[1] if numero else "",
                    "tipo": ", ".join(KX_TIPOS[m] for m in marcas if m in KX_TIPOS),
                    "formato": "3D" if "3D" in marcas else "",
                    "audio": next((m for m in marcas if m in ("LEG", "DUB")), ""),
                })
    return sessoes


def kinoplex(hoje):
    cinemas, filmes, sessoes = [], {}, []
    fim = hoje + timedelta(days=DIAS)
    for numero, nome, bairro, perto in KINOPLEX:
        cid = f"kinoplex-{numero}"
        cinemas.append({"id": cid, "fonte": "kinoplex", "nome": nome, "bairro": bairro,
                        "perto": perto, "url": f"{KX}/cinema/cinema/{numero}"})
        datas = baixar(f"{KX}/home/_programacao_datas.php?c={numero}")
        for dia in sorted(set(re.findall(r"dia_(\d{8})", datas))):
            d = datetime.strptime(dia, "%Y%m%d").date()
            if hoje <= d < fim:
                pagina = baixar(f"{KX}/home/_programacao_filmes.php?c={numero}&d={dia}&f=")
                sessoes += ler_pagina_kinoplex(pagina, cid, d.isoformat(), filmes)
    return cinemas, filmes, sessoes


# ----------------------------------------------------------------- Cinemark

CM = "https://www.cinemark.com.br"
CM_DADOS = "https://br-www-frontend-ext-prod.cinemark.com.br/bff-api/v1"
CM_RIO = 7043  # número da cidade; a resposta inclui municípios vizinhos, filtrados abaixo
CINEMARK = [
    (728, "Cinemark Botafogo", "Botafogo"),
    (692, "Cinemark Carioca Shopping", "Vila Kosmos"),
    (719, "Cinemark Downtown", "Barra da Tijuca"),
    (2112, "Cinemark Metropolitano Barra", "Barra da Tijuca"),
    (2106, "Cinemark Village Mall", "Barra da Tijuca"),
]
CM_AUDIO = {10: "ORI", 20: "DUB", 30: "LEG"}
CM_TIPOS = {1: "D-BOX", 2: "XD", 3: "IMAX", 4: "Ingresso azul", 5: "Premier",
            9: "CineMaterna", 10: "Infinity Vision"}


def ler_sessoes_cinemark(dados, filme, inicio, fim):
    cinemas = {numero for numero, _, _ in CINEMARK}
    sessoes = []
    for local in dados:
        if local.get("theaterId") not in cinemas:
            continue
        for sala in local.get("rooms") or []:
            marcas = sala.get("features") or []
            for sessao in sala.get("sessions") or []:
                data, _, hora = (sessao.get("date") or "").partition("T")
                if inicio <= data < fim and hora_valida(hora[:5]):
                    sessoes.append({
                        "cinema": f"cinemark-{local['theaterId']}", "data": data,
                        "hora": hora[:5], "filme": filme,
                        "sala": str(sala.get("number") or ""),
                        "tipo": ", ".join(CM_TIPOS[m] for m in marcas if m in CM_TIPOS),
                        "formato": "3D" if 6 in marcas else "",
                        "audio": CM_AUDIO.get(sala.get("audio"), ""),
                    })
    return sessoes


def cinemark(hoje):
    cinemas = [{"id": f"cinemark-{n}", "fonte": "cinemark", "nome": nome,
                "bairro": bairro, "url": f"{CM}/cinema"} for n, nome, bairro in CINEMARK]
    em_cartaz = {}
    for lista in ("onDisplayByCity", "preSaleByCity"):
        dados = json.loads(baixar(
            f"{CM_DADOS}/movies/{lista}?cityId={CM_RIO}&pageNumber=1&pageSize=9999"))
        for filme in dados.get("dataResult") or []:
            em_cartaz[filme["id"]] = filme
    filmes, sessoes = {}, []
    fim = (hoje + timedelta(days=DIAS)).isoformat()
    for numero, filme in em_cartaz.items():
        dados = json.loads(baixar(f"{CM_DADOS}/sessions/movieAndCity?movieId={numero}"
                                  f"&cityId={CM_RIO}&pageNumber=1&pageSize=9999"))
        fid = f"cinemark-{numero}"
        novas = ler_sessoes_cinemark(dados.get("dataResult") or [], fid, hoje.isoformat(), fim)
        if novas:
            sessoes += novas
            filmes[fid] = {
                "titulo": arrumar_titulo(tirar_caixa_alta(filme["name"])),
                "genero": filme.get("genre") or "",
                "duracao": filme.get("duration") or 0,
                "idade": idade(filme.get("ageIndication")),
            }
    return cinemas, filmes, sessoes


# ------------------------------------------------------------------- Junção

FONTES = [
    ("estacao", "Grupo Estação", GE, estacao),
    ("cinesystem", "Cinesystem", CS, cinesystem),
    ("kinoplex", "Kinoplex", KX, kinoplex),
    ("cinemark", "Cinemark", CM, cinemark),
]


def achar_filme(titulo, conhecidos):
    """Número do filme já conhecido com o mesmo título, ou None."""
    chave = chave_titulo(titulo)
    if chave in conhecidos:
        return conhecidos[chave]
    # "Nosso Lar 3" e "Nosso Lar 3 - Vida Eterna": aceita só se terminar em número
    parecidos = {v for k, v in conhecidos.items()
                 if (k.startswith(chave + " ") and chave[-1:].isdigit())
                 or (chave.startswith(k + " ") and k[-1:].isdigit())}
    return parecidos.pop() if len(parecidos) == 1 else None


def juntar(resultados, antigo, agora):
    """resultados: {fonte: (cinemas, filmes, sessoes) ou texto do erro}"""
    hoje, carimbo = agora.date().isoformat(), agora.isoformat(timespec="minutes")
    saida = {"atualizado": carimbo, "fontes": [], "cinemas": [], "filmes": {}, "sessoes": []}
    antigas = {f["id"]: f for f in antigo.get("fontes", [])}
    for fid, nome, url, _ in FONTES:
        r = resultados[fid]
        ok = not isinstance(r, str)
        if ok:
            cinemas, filmes, sessoes = r
        else:
            cinemas = [c for c in antigo.get("cinemas", []) if c["fonte"] == fid]
            ids = {c["id"] for c in cinemas}
            sessoes = [s for s in antigo.get("sessoes", [])
                       if s["cinema"] in ids and s["data"] >= hoje]
            filmes = {s["filme"]: antigo["filmes"][s["filme"]] for s in sessoes}
        saida["fontes"].append({
            "id": fid, "nome": nome, "url": url, "ok": ok,
            "atualizado": carimbo if ok else antigas.get(fid, {}).get("atualizado", ""),
        })
        # o Cinemark numera os filmes de outro jeito; aqui eles são reconhecidos pelo título
        conhecidos = {chave_titulo(f["titulo"]): k for k, f in saida["filmes"].items()}
        troca = {k: (k if k in saida["filmes"] else achar_filme(f["titulo"], conhecidos) or k)
                 for k, f in filmes.items() if k.startswith("cinemark-")}
        filmes = {troca.get(k, k): f for k, f in filmes.items()}
        sessoes = [{**s, "filme": troca.get(s["filme"], s["filme"])} for s in sessoes]
        saida["cinemas"] += cinemas
        saida["sessoes"] += sessoes
        for chave, filme in filmes.items():
            base = saida["filmes"].setdefault(chave, dict(filme))
            for campo, valor in filme.items():
                base[campo] = base[campo] or valor
    unicas = {tuple(s.values()): s for s in saida["sessoes"]}
    saida["sessoes"] = sorted(unicas.values(), key=lambda s: (s["data"], s["hora"], s["cinema"]))
    return saida


def gravar(saida):
    SAIDA.parent.mkdir(exist_ok=True)
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":"))
                     .replace("},{", "},\n{"), encoding="utf-8")


def main():
    agora = datetime.now(RIO)
    antigo = json.loads(SAIDA.read_text(encoding="utf-8")) if SAIDA.exists() else {}
    resultados = {}
    for fid, nome, _, ler in FONTES:
        try:
            r = ler(agora.date())
            if not r[2]:
                raise ValueError("nenhuma sessão encontrada; o site pode ter mudado")
            resultados[fid] = r
            print(f"{nome}: {len(r[2])} sessões")
        except Exception as erro:  # uma fonte com defeito não derruba a outra
            resultados[fid] = f"{type(erro).__name__}: {erro}"
            print(f"::warning::{nome} falhou. {resultados[fid]}")
    if all(isinstance(r, str) for r in resultados.values()):
        sys.exit("Nenhuma fonte respondeu. A programação anterior foi mantida.")
    gravar(juntar(resultados, antigo, agora))


if __name__ == "__main__":
    main()
