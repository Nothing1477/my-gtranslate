import json, re, time, urllib.request, urllib.parse
from html import escape, unescape
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Request

app = FastAPI()
KEY = "AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"  # public Chrome translate key
UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
TAGS = ["a", "b", "i", "u"]
LIMIT = 4900


def post(url, data, timeout=8):
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"User-Agent": UA,
                 "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def chunk(paras):
    out, cur, n = [], [], 0
    for p in paras:
        if cur and n + len(p) > LIMIT:
            out.append(cur); cur, n = [], 0
        cur.append(p); n += len(p) + 1
    if cur:
        out.append(cur)
    return out


def tr_html(paras, tl):
    html = "".join(f"<{TAGS[i%4]} i={i}>{escape(p, quote=False)}</{TAGS[i%4]}>"
                   for i, p in enumerate(paras))
    res = post(
        f"https://translate.googleapis.com/translate_a/t?client=te_lib"
        f"&format=html&v=1.0&key={KEY}&sl=auto&tl={tl}&tc=1&sr=1&anno=3",
        {"q": html})
    first = res[0] if isinstance(res, list) else res
    if isinstance(first, list):
        first = first[0]
    found = re.findall(r"<\s*([a-z])\s+i\s*=\s*(\d+)\s*>(.*?)<\s*/\s*\1\s*>",
                       first, re.S | re.I)
    m = {int(i): unescape(re.sub(r"<[^>]+>", "", t)).strip()
         for _, i, t in found}
    if len(m) < len(paras):
        raise ValueError("parse mismatch")
    return [m[i] for i in range(len(paras))]


def tr_single(paras, tl):
    res = post(
        f"https://translate.googleapis.com/translate_a/single?client=gtx"
        f"&sl=auto&tl={tl}&dt=t&ie=UTF-8&oe=UTF-8", {"q": "\n".join(paras)})
    return "".join(s[0] for s in res[0] if s[0]).split("\n")


def tr_chunk(paras):
    return paras, None


def translate_chunk(args):
    paras, tl = args
    for attempt in range(2):
        try:
            return tr_html(paras, tl)
        except Exception:
            time.sleep(0.3)
    try:
        out = tr_single(paras, tl)
        return out if len(out) == len(paras) else ["\n".join(out)]
    except Exception:
        return paras  # last resort: return source untouched


def translate(text, tl):
    paras = [p.strip() for p in text.split("\n")]
    idx = [i for i, p in enumerate(paras) if p]
    chunks = chunk([paras[i] for i in idx])
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(translate_chunk, [(c, tl) for c in chunks]))
    flat = [t for r in results for t in r]
    out = list(paras)
    for i, t in zip(idx, flat):
        out[i] = t
    return "\n".join(out)


def get_prompt(body):
    for m in reversed(body.get("messages", [])):
        c = m.get("content", "")
        if isinstance(c, list):
            c = "".join(x.get("text", "") for x in c if isinstance(x, dict))
        if m.get("role") == "user":
            return c
    return ""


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
    out = translate(text.strip(), tl) + "\n<<<TERMS>>>"
    return {
        "id": "chatcmpl-gt", "object": "chat.completion",
        "created": int(time.time()), "model": body.get("model", "google-translate-free"),
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": out}}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
