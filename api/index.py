import json, re, time, random, urllib.request, urllib.parse
from html import escape, unescape
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Request

app = FastAPI()
VERSION = "v16"
UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
TAGS = ["a", "b", "i", "u"]
LIMIT = 4999
OVERHEAD = 14
PA_URL = "https://translate-pa.googleapis.com/v1/translateHtml"
PA_KEY = "AIzaSyATBXajvzQLTDHEQbcpq0Ihe0vWDHmO520"


def post(url, data, timeout=8, raw=False):
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"User-Agent": UA,
                 "Referer": "https://translate.google.com/",
                 "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode()
    return body if raw else json.loads(body)


def lang_of(text):
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    return "auto"


def chunk(paras):
    out, cur, n = [], [], 0
    for p in paras:
        cost = len(p) + OVERHEAD
        if cur and n + cost > LIMIT:
            out.append(cur); cur, n = [], 0
        cur.append(p); n += cost
    if cur:
        out.append(cur)
    return out


def pa_call(texts, sl, tl, client):
    body = json.dumps([[texts, sl, tl], client],
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        PA_URL, data=body,
        headers={"User-Agent": UA,
                 "Content-Type": "application/json+protobuf",
                 "X-Goog-API-Key": PA_KEY})
    with urllib.request.urlopen(req, timeout=7) as r:
        return json.loads(r.read().decode("utf-8"))


def tr_pa(paras, sl, tl):
    texts = [escape(p, quote=False) for p in paras]
    last = None
    for client in ("te_lib", "wt_lib"):
        try:
            res = pa_call(texts, sl, tl, client)
            out = [unescape(t or "").strip() for t in res[0]]
            if len(out) != len(paras):
                raise ValueError(f"pa count {len(out)}/{len(paras)}")
            return out
        except Exception as e:
            last = e
    raise last


def tr_pab(paras, sl, tl):
    text = "<br>".join(escape(p, quote=False) for p in paras)
    res = pa_call([text], sl, tl, "te_lib")
    parts = re.split(r"\s*<br\s*/?>\s*", res[0][0])
    out = [unescape(x).strip() for x in parts]
    if len(out) != len(paras):
        raise ValueError(f"pab count {len(out)}/{len(paras)}")
    return out


def tr_batch(paras, sl, tl):
    inner = json.dumps([["\n".join(paras), sl, tl, True], [None]],
                       ensure_ascii=False)
    freq = json.dumps([[["MkEWBc", inner, None, "generic"]]],
                      ensure_ascii=False)
    url = ("https://translate.google.com/_/TranslateWebserverUi/data/batchexecute"
           "?rpcids=MkEWBc&source-path=%2F"
           "&bl=boq_translate-webserver_20240101.00_p0&hl=en"
           "&soc-app=1&soc-platform=1&soc-device=1"
           f"&_reqid={random.randint(100000, 999999)}&rt=c")
    body = post(url, {"f.req": freq}, raw=True)
    for line in body.split("\n"):
        if '"wrb.fr"' in line:
            outer = json.loads(line)
            data = json.loads(outer[0][2])
            segs = data[1][0][0][5]
            text = "".join(s[0] for s in segs if s and s[0])
            out = text.split("\n")
            if len(out) != len(paras):
                raise ValueError(f"line mismatch {len(out)}/{len(paras)}")
            return [x.strip() for x in out]
    raise ValueError("no wrb.fr in response")


def tr_html(paras, sl, tl):
    html = "".join(f"<{TAGS[i%4]} i={i}>{escape(p, quote=False)}</{TAGS[i%4]}>"
                   for i, p in enumerate(paras))
    last = None
    for url in (
        f"https://translate.google.com/translate_a/t?client=webapp"
        f"&sl={sl}&tl={tl}&hl={tl}&format=html&v=1.0&tc=1&sr=1",
        f"https://translate.googleapis.com/translate_a/t?client=gtx"
        f"&format=html&sl={sl}&tl={tl}&dt=t",
    ):
        try:
            res = post(url, {"q": html})
            break
        except Exception as e:
            last = e
    else:
        raise last
    first = res[0] if isinstance(res, list) else res
    if isinstance(first, list):
        first = first[0]
    found = re.findall(r"<\s*([a-z])\s+i\s*=\s*(\d+)\s*>(.*?)<\s*/\s*\1\s*>",
                       first, re.S | re.I)
    m = {int(i): unescape(re.sub(r"<[^>]+>", "", t)).strip()
         for _, i, t in found}
    if len(m) < len(paras):
        raise ValueError(f"parse mismatch {len(m)}/{len(par
