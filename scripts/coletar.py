#!/usr/bin/env python3
"""JurisProtege — coleta diária de notícias (somente fontes oficiais).

Fontes: Agência Câmara (RSS oficial) e Agência Senado (RSS oficial e páginas de
tema "Violência", "Feminicídio" e "Direitos da Mulher").
Regras: grava apenas título, data, fonte e link originais; não reescreve nem
resume conteúdo; não inventa dados. Em falha de uma fonte, preserva o que já havia.
"""
import json, re, sys, html
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin
import requests, feedparser
from bs4 import BeautifulSoup

UA = {"User-Agent": "JurisProtege/1.0 (+https://jurisprotege.netlify.app)"}
TZ = timezone(timedelta(hours=-3))
MAX_ITENS = 60
JANELA_DIAS = 120
PALAVRAS = [
    "violência doméstica", "violencia domestica", "maria da penha", "11.340",
    "feminicídio", "feminicidio", "medida protetiva", "medidas protetivas",
    "violência contra a mulher", "violência contra mulher", "violência familiar",
    "violência de gênero", "violência psicológica", "agressor", "stalking",
    "perseguição", "estatuto da vítima",
]
SENADO_TEMAS = ["Violência", "Feminicídio", "Direitos da Mulher"]


def relevante(texto):
    t = (texto or "").lower()
    return any(p in t for p in PALAVRAS)


def get(url):
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return r


def coletar_camara():
    d = feedparser.parse(get("https://www.camara.leg.br/noticias/rss/ultimas-noticias").content)
    itens = []
    for e in d.entries:
        if not relevante(e.get("title", "") + " " + e.get("summary", "")):
            continue
        dt = parsedate_to_datetime(e.published).astimezone(TZ) if e.get("published") else None
        itens.append({"titulo": html.unescape(e.title).strip(), "url": e.link,
                      "fonte": "Agência Câmara", "data": dt.date().isoformat() if dt else None})
    return itens


def coletar_senado_rss():
    d = feedparser.parse(get("https://www12.senado.leg.br/noticias/rss.xml").content)
    itens = []
    for e in d.entries:
        if not relevante(e.get("title", "") + " " + e.get("summary", "")):
            continue
        dt = parsedate_to_datetime(e.published).astimezone(TZ) if e.get("published") else None
        itens.append({"titulo": html.unescape(e.title).strip(), "url": e.link,
                      "fonte": "Agência Senado", "data": dt.date().isoformat() if dt else None})
    return itens


def coletar_senado_temas():
    itens = []
    for tema in SENADO_TEMAS:
        base = "https://www12.senado.leg.br/noticias/tags/" + quote(tema)
        soup = BeautifulSoup(get(base).text, "html.parser")
        for a in soup.find_all("a", href=True):
            m = re.search(r"/noticias/materias/(\d{4})/(\d{2})/(\d{2})/", a["href"])
            titulo = a.get_text(" ", strip=True)
            if not m or len(titulo) < 15:
                continue
            itens.append({"titulo": titulo, "url": urljoin(base, a["href"]),
                          "fonte": "Agência Senado", "data": "-".join(m.groups())})
    return itens


def main():
    try:
        antigo = json.load(open("data/noticias.json", encoding="utf-8")).get("items", [])
    except Exception:
        antigo = []
    novos, falhas = [], []
    for nome, fn in (("Câmara RSS", coletar_camara), ("Senado RSS", coletar_senado_rss),
                     ("Senado temas", coletar_senado_temas)):
        try:
            novos += fn()
        except Exception as ex:
            falhas.append(f"{nome}: {ex}")
    limite = (datetime.now(TZ) - timedelta(days=JANELA_DIAS)).date().isoformat()
    por_url = {}
    for it in antigo + novos:
        if it.get("url") and it.get("data") and it["data"] >= limite:
            por_url[it["url"].split("?")[0]] = it
    itens = sorted(por_url.values(), key=lambda x: x["data"], reverse=True)[:MAX_ITENS]
    agora = datetime.now(TZ)
    saida = {"atualizado": agora.strftime("%d/%m/%Y %H:%M"), "atualizado_iso": agora.isoformat(),
             "fontes": ["Agência Câmara", "Agência Senado"], "falhas": falhas,
             "total": len(itens), "items": itens}
    if not novos and falhas and not antigo:
        print("Nenhuma fonte respondeu:", falhas); sys.exit(1)
    json.dump(saida, open("data/noticias.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(itens)} itens; falhas: {falhas}")


if __name__ == "__main__":
    main()
