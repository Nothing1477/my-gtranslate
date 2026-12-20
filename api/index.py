import json, re, time, urllib.request, urllib.parse
from html import escape, unescape
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Request

app = FastAPI()
VERSION = "v4"
KEY = "AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"
UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
TAGS = ["a", "b", "i", "u"]
LIMIT = 4999
OVERHEAD = 14  # tag cost per paragraph


def post(url, data, timeout=8):
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"User-Agent": UA,
                 "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def lang_of(text):
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", text):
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
    paras, sl, tl = args
    err = ""
    for _ in range(2):
        try:
            return tr_html(paras, sl, tl), "html", ""
        except Exception as e:
            err = repr(e)
            time.sleep(0.3)
    try:
        out = tr_single(paras, sl, tl)
        if len(out) != len(paras):
            out = ["\n".join(out)]
        return out, "single", err
    except Exception as e:
        return paras, "failed", err + " | " + repr(e)


def translate(text, tl):
    sl = lang_of(text)
    paras = [p.strip() for p in text.split("\n")]
    idx = [i for i, p in enumerate(paras) if p]
    chunks = chunk([paras[i] for i in idx])
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(translate_chunk, [(c, sl, tl) for c in chunks]))
    flat = [t for r in results for t in r[0]]
    out = list(paras)
    for i, t in zip(idx, flat):
        out[i] = t
    info = {"version": VERSION, "sl": sl,
            "methods": [r[1] for r in results],
            "errors": [r[2] for r in results if r[2]]}
    return "\n".join(out), info


def get_prompt(body):
    for m in reversed(body.get("messages", [])):
        c = m.get("content", "")
        if isinstance(c, list):
            c = "".join(x.get("text", "") for x in c if isinstance(x, dict))
        if m.get("role") == "user":
            return c
    return ""


@app.get("/test")
def test(q: str = "小猫咪是软乎乎的小崽子[咻~]", tl: str = "ar"):
    out, info = translate(q, tl)
    return {**info, "result": out}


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
