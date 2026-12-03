#!/usr/bin/env python3
"""JurisProtege — coleta diária de notícias (somente fontes oficiais).

Fontes: portais jurídicos (Conjur, STJ, STF — RSS) e, complementarmente, Agência
Câmara e Agência Senado (RSS e páginas de tema "Violência", "Feminicídio" e
"Direitos da Mulher").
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
MAX_ITENS = 400
JANELA_DIAS = 183  # cerca de 6 meses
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


MESES_PT = {"jan":1,"fev":2,"mar":3,"abr":4,"mai":5,"jun":6,"jul":7,"ago":8,"set":9,"out":10,"nov":11,"dez":12}
MESES_EN = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}


def parse_data(txt):
    """Aceita RFC 822 e o formato do STJ ('Qua, dez 2 2026 21:18:00'). Retorna ISO (AAAA-MM-DD) ou None."""
    if not txt:
        return None
    try:
        return parsedate_to_datetime(txt).astimezone(TZ).date().isoformat()
    except Exception:
        pass
    m = re.search(r"([A-Za-zç]{3})\w*\s+(\d{1,2})\s+(\d{4})", txt)
    if m:
        mes = MESES_PT.get(m.group(1).lower()) or MESES_EN.get(m.group(1).lower())
        if mes:
            return f"{int(m.group(3)):04d}-{mes:02d}-{int(m.group(2)):02d}"
    return None


def feed_generico(url, fonte, exigir_tema=True):
    d = feedparser.parse(get(url).content)
    itens = []
    for e in d.entries:
        if exigir_tema and not relevante(e.get("title", "") + " " + e.get("summary", "")):
            continue
        data = parse_data(e.get("published") or e.get("updated"))
        if not data:
            continue
        itens.append({"titulo": html.unescape(e.title).strip(), "url": e.link, "fonte": fonte, "data": data})
    return itens


def coletar_conjur():
    return feed_generico("https://conjur.com.br/feed/", "Conjur")


def coletar_stj():
    return feed_generico("https://res.stj.jus.br/hrestp-c-portalp/RSS.xml", "STJ")


def coletar_stf():
    return feed_generico("https://noticias.stf.jus.br/feed/", "STF")


def coletar_cnj():
    """Busca no portal do CNJ (API do WordPress) todas as matérias da janela; filtra por título e resumo."""
    desde = (datetime.now(TZ) - timedelta(days=JANELA_DIAS)).strftime("%Y-%m-%dT00:00:00")
    itens = {}
    for termo in ("violência contra a mulher", "violência doméstica", "feminicídio", "Maria da Penha", "medidas protetivas"):
        pagina, total = 1, 1
        while pagina <= min(total, 10):
            r = requests.get("https://www.cnj.jus.br/wp-json/wp/v2/posts", headers=UA, timeout=30, params={
                "search": termo, "after": desde, "per_page": 50, "page": pagina, "_fields": "date,link,title,excerpt"})
            r.raise_for_status()
            total = int(r.headers.get("X-WP-TotalPages", 1))
            for p in r.json():
                titulo = html.unescape(p["title"]["rendered"]).strip()
                resumo = html.unescape(re.sub(r"<[^>]+>", " ", p.get("excerpt", {}).get("rendered", "")))
                if relevante(titulo + " " + resumo):
                    itens[p["link"]] = {"titulo": titulo, "url": p["link"], "fonte": "CNJ", "data": p["date"][:10]}
            pagina += 1
    return list(itens.values())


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
    for nome, fn in (("Conjur", coletar_conjur), ("STJ", coletar_stj), ("STF", coletar_stf), ("CNJ", coletar_cnj),
                     ("Câmara RSS", coletar_camara), ("Senado RSS", coletar_senado_rss),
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
             "fontes": ["Conjur", "STJ", "STF", "CNJ", "Agência Câmara", "Agência Senado"], "falhas": falhas,
             "total": len(itens), "items": itens}
    if not novos and falhas and not antigo:
        print("Nenhuma fonte respondeu:", falhas); sys.exit(1)
    json.dump(saida, open("data/noticias.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(itens)} itens; falhas: {falhas}")


if __name__ == "__main__":
    main()
