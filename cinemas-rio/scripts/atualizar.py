#!/usr/bin/env python3
"""Lê a programação nos sites dos exibidores e grava data/programacao.json.

Fontes: Grupo Estação e Cinesystem (só o município do Rio de Janeiro).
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
            if erro.code != 404:
                raise
            regras.parse([])  # o site não publica robots.txt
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
            r'<span class="rooms">\s*<span>(.*?)</span>(.*?)</span>', bloco, re.S)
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


# ------------------------------------------------------------------- Junção

FONTES = [
    ("estacao", "Grupo Estação", GE, estacao),
    ("cinesystem", "Cinesystem", CS, cinesystem),
]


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
