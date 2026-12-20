import json, re, time, random, urllib.request, urllib.parse
from html import escape, unescape
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Request

app = FastAPI()
VERSION = "v11"
KEY = "AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"
UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
TAGS = ["a", "b", "i", "u"]
LIMIT = 4999
OVERHEAD = 14
_TKK = {"v": None, "t": 0.0}


def post(url, data, timeout=8, raw=False):
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"User-Agent": UA,
                 "Referer": "https://translate.google.com/",
                 "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode()
    return body if raw else json.loads(body)


TKK_URLS = (
    "https://translate.googleapis.com/translate_a/element.js",
    "https://translate.googleapis.com/translate_a/element.js"
    "?cb=googleTranslateElementInit",
    "https://translate.google.com/translate_a/element.js",
)


def fetch_js(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=6) as r:
        return r.read().decode("utf-8", "ignore")


def find_tkk(js):
    m = (re.search(r"ctkk\W{1,12}(\d+\.\d+)", js)
         or re.search(r"tkk\W{1,12}(\d+\.\d+)", js))
    return m.group(1) if m else None


def get_tkk():
    if _TKK["v"] and time.time() - _TKK["t"] < 1800:
        return _TKK["v"]
    for url in TKK_URLS:
        try:
            v = find_tkk(fetch_js(url))
        except Exception:
            continue
        if v:
            _TKK["v"] = v
            _TKK["t"] = time.time()
            return v
    raise ValueError("ctkk not found")


def _rot(a, b):
    c = 0
    while c < len(b) - 2:
        d = b[c + 2]
        d = ord(d) - 87 if d >= "a" else int(d)
        d = (a % 0x100000000) >> d if b[c + 1] == "+" else a << d
        a = (a + d) & 0xFFFFFFFF if b[c] == "+" else a ^ d
        c += 3
    return a


def make_tk(text, tkk):
    parts = tkk.split(".")
    h = int(parts[0])
    seed = int(parts[1]) if len(parts) > 1 else 0
    a = h
    for v in text.encode("utf-8"):
        a += v
        a = _rot(a, "+-a^+6")
    a = _rot(a, "+-3^+b+-f")
    a ^= seed
    if a < 0:
        a = (a & 2147483647) + 2147483648
    a %= 1000000
    return f"{a}.{a ^ h}"


def lang_of(text):
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", text):
        if re.search(r"[們這個來說對時會開學國與為將過還從麼裡樣聽見買賣愛歡雖點應貓媽]", text):
            return "zh-TW"
        return "zh-CN"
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


def parse_te(res, n):
    first = res[0] if isinstance(res, list) else res
    if isinstance(first, list):
        first = first[0]
    found = re.findall(r"<a\s+i\s*=\s*['\"]?(\d+)['\"]?\s*>(.*?)</a\s*>",
                       first, re.S | re.I)
    m = {}
    for i, t in found:
        t = re.sub(r"<i>.*?</i>", "", t, flags=re.S | re.I)
        m[int(i)] = unescape(re.sub(r"<[^>]+>", "", t)).strip()
    if len(m) < n:
        raise ValueError(f"te parse {len(m)}/{n}: {str(first)[:160]}")
    return [m[i] for i in range(n)]


def tr_te(paras, sl, tl):
    html = "".join(f"<a i={i}>{escape(p, quote=False)}</a>"
                   for i, p in enumerate(paras))
    tk = make_tk(html, get_tkk())
    base = ("https://translate.googleapis.com/translate_a/t?anno=3"
            "&client=te_lib&format=html&v=1.0&logld=vTE_20200210_00"
            f"&sl={sl}&tl={tl}&sp=nmt&tc=1&sr=1&tk={tk}")
    last = None
    for url in (base + f"&key={KEY}", base):
        try:
            return parse_te(post(url, {"q": html}), len(paras))
        except Exception as e:
            last = e
    raise last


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
        raise ValueError(f"parse mismatch {len(m)}/{len(paras)}")
    return [m[i] for i in range(len(paras))]


def tr_single(paras, sl, tl):
    res = post(
        f"https://translate.googleapis.com/translate_a/single?client=gtx"
        f"&sl={sl}&tl={tl}&dt=t&ie=UTF-8&oe=UTF-8", {"q": "\n".join(paras)})
    return "".join(s[0] for s in res[0] if s[0]).split("\n")


def translate_chunk(args):
    paras, sl, tl, only = args
    errs = []
    steps = [("te", tr_te), ("html", tr_html),
             ("batch", tr_batch), ("single", tr_single)]
    if only:
        steps = [s for s in steps if s[0] == only]
    for name, fn in steps:
        for _ in range(2):
            try:
                out = fn(paras, sl, tl)
                if len(out) != len(paras):
                    out = ["\n".join(out)]
                return out, name, errs
            except Exception as e:
                errs.append(f"{name}: {e!r}")
                time.sleep(0.3)
    return paras, "failed", errs


def translate(text, tl, sl=None, only=None):
    sl = sl or lang_of(text)
    paras = [p.strip() for p in text.split("\n")]
    idx = [i for i, p in enumerate(paras) if p]
    chunks = chunk([paras[i] for i in idx])
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(translate_chunk,
                              [(c, sl, tl, only) for c in chunks]))
    flat = [t for r in results for t in r[0]]
    out = list(paras)
    for i, t in zip(idx, flat):
        out[i] = t
    info = {"version": VERSION, "sl": sl,
            "methods": [r[1] for r in results],
            "errors": [e for r in results for e in r[2]]}
    return "\n".join(out), info


def get_prompt(body):
    for m in reversed(body.get("messages", [])):
        c = m.get("content", "")
        if isinstance(c, list):
            c = "".join(x.get("text", "") for x in c if isinstance(x, dict))
        if m.get("role") == "user":
            return c
    return ""


@app.get("/tkk")
def tkk():
    out = {"version": VERSION}
    for url in TKK_URLS:
        try:
            js = fetch_js(url)
            i = js.find("tkk")
            out[url] = {
                "len": len(js),
                "found": find_tkk(js),
                "head": js[:150],
                "near": js[max(0, i - 40):i + 100] if i >= 0 else None,
            }
        except Exception as e:
            out[url] = repr(e)
    return out


@app.get("/test")
def test(q: str = "小猫咪是软乎乎的小崽子[咻~]", tl: str = "ar",
         sl: str = "", m: str = ""):
    out, info = translate(q, tl, sl or None, m or None)
    return {**info, "result": out}


@app.get("/compare")
def compare(q: str, tl: str = "ar"):
    combos = [(sl, m) for sl in ("zh-TW", "zh-CN", "auto")
              for m in ("te", "html", "batch", "single")]

    def run(c):
        out, info = translate(q, tl, c[0], c[1])
        return f"{c[0]} | {c[1]} | {info['methods'][0]}", out

    with ThreadPoolExecutor(max_workers=12) as ex:
        return dict(ex.map(run, combos))


@app.get("/v1/models")
def models():
    return {"object": "list",
            "data": [{"id": "google-translate-free", "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    prompt = get_prompt(body)
    tl = "en" if re.search(r"(?i)\b(into|to)\s+english\b", prompt) else "ar"
    text = prompt.split("TEXT:", 1)[1] if "TEXT:" in prompt else prompt
    out, _ = translate(text.strip(), tl)
    return {
        "id": "chatcmpl-gt", "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", "google-translate-free"),
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant",
                                 "content": out + "\n<<<TERMS>>>"}}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0,
                  "total_tokens": 0},
    }
