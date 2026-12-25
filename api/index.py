import json, re, time, random, urllib.request, urllib.parse
import os, hmac
from html import escape, unescape
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
API_KEY = os.environ.get("API_KEY", "")
LOG = []


def authorized(auth_header, key_param=""):
    if not API_KEY:
        return True
    token = str(auth_header or "").removeprefix("Bearer ").strip()
    want = API_KEY.encode("utf-8")
    return (hmac.compare_digest(token.encode("utf-8"), want)
            or hmac.compare_digest(str(key_param).encode("utf-8"), want))


def deny():
    return JSONResponse(
        {"error": {"message": "Invalid API key",
                   "type": "invalid_request_error"}},
        status_code=401)
VERSION = "v26"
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
    steps = [("pa", tr_pa), ("pab", tr_pab), ("html", tr_html),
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


@app.get("/test")
def test(q: str = "小猫咪是软乎乎的小崽子[咻~]", tl: str = "ar",
         sl: str = "", m: str = "", key: str = ""):
    if not authorized("", key):
        return {"version": VERSION}
    out, info = translate(q, tl, sl or None, m or None)
    return {**info, "result": out}


@app.get("/compare")
def compare(q: str, tl: str = "ar", key: str = ""):
    if not authorized("", key):
        return deny()
    combos = [(sl, m) for sl in ("auto", "zh-TW")
              for m in ("pa", "pab", "html", "batch")]

    def run(c):
        out, info = translate(q, tl, c[0], c[1])
        return f"{c[0]} | {c[1]} | {info['methods'][0]}", out

    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(run, combos))


@app.get("/debug")
def debug(key: str = ""):
    if not authorized("", key):
        return {"version": VERSION}
    return LOG


@app.get("/v1/models")
def models():
    return {"object": "list",
            "data": [{"id": "google-translate-free", "object": "model"}]}


LANGS = {"arabic": "ar", "english": "en", "french": "fr", "spanish": "es",
         "german": "de", "russian": "ru", "turkish": "tr", "indonesian": "id",
         "japanese": "ja", "korean": "ko", "chinese": "zh-CN",
         "portuguese": "pt", "italian": "it", "persian": "fa"}
CH_WORD = {"ar": "الفصل", "en": "Chapter"}
CH_RE = re.compile(r"^\s*第\s*(\d+)\s*章\s*(?:第\s*\d+\s*章)?\s*[:：]?\s*(.*)$")
MARK_RE = re.compile(r"^=== ([A-Z ]+) ===[ \t]*$", re.M)
NUM_RE = re.compile(r"^\s*(\d+)\s*[.)]\s*(.*)$")


def target_lang(prompt):
    head = re.split(r"TEXT:|TITLES:|^=== [A-Z]", prompt, maxsplit=1,
                    flags=re.M)[0]
    m = re.search(r"(?i)\b(?:into|to)\s+(" + "|".join(LANGS) + r")\b", head)
    return LANGS[m.group(1).lower()] if m else "ar"


def clean_note(t):
    def rep(m):
        s = m.group(0)
        if len(s) > 32 or re.search(r"[\u4e00-\u9fff]", s):
            return ""
        return s
    return re.sub(r"\s*[（(][^()（）]*[)）]", rep, t).strip()


def do_titles(prompt, tl):
    body = prompt.split("TITLES:", 1)[1]
    items = []
    for line in body.split("\n"):
        m = NUM_RE.match(line)
        if m:
            items.append((m.group(1), m.group(2).strip()))
    if not items:
        return None
    word = CH_WORD.get(tl)
    parts = []
    for _, t in items:
        mm = CH_RE.match(t) if word else None
        parts.append((mm.group(1), mm.group(2).strip()) if mm else (None, t))
    rests = [r for _, r in parts if r]
    tr = []
    if rests:
        tr = translate("\n".join(rests), tl)[0].split("\n")
        if len(tr) != len(rests):
            tr = [translate(r, tl)[0] for r in rests]
    it = iter(tr)
    lines = []
    for (idx, _), (num, rest) in zip(items, parts):
        t = clean_note(next(it)) if rest else ""
        if num is not None:
            t = f"{word} {num}: {t}" if t else f"{word} {num}"
        lines.append(f"{idx}. {t}")
    return "\n".join(lines)


def do_meta(prompt, tl):
    ms = list(MARK_RE.finditer(prompt))
    if not ms:
        return None
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(prompt)
        body = prompt[m.end():end].strip()
        tr = translate(body, tl)[0] if body else ""
        if m.group(1).strip() == "TITLE":
            tr = re.sub(r"(?<![.\u2026])[.\u3002]\s*$", "", tr.strip())
        out.append(f"=== {m.group(1)} ===\n{tr}")
    return "\n".join(out)


def handle_special(prompt, tl):
    try:
        if "TITLES:" in prompt:
            return do_titles(prompt, tl)
        if "TEXT:" not in prompt and MARK_RE.search(prompt):
            return do_meta(prompt, tl)
    except Exception:
        return None
    return None


def translate_mode(text, tl, model):
    m = re.sub(r"\s+", "", str(model)).lower()
    if "en+ar" not in m or tl != "ar":
        return translate(text, tl)[0]
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_en = ex.submit(translate, text, "en")
        f_ar = ex.submit(translate, text, "ar")
        en = f_en.result()[0]
        ar = f_ar.result()[0]
    src = text.split("\n")
    en_l, ar_l = en.split("\n"), ar.split("\n")
    if not (len(src) == len(en_l) == len(ar_l)):
        return ar
    out = []
    for s, e, a in zip(src, en_l, ar_l):
        if s.strip():
            out.append(e)
            out.append(a)
        else:
            out.append("")
    return "\n".join(out)


NUM_PAT = r"[0-9零一二三四五六七八九十百千两兩]+"
LEAD_RE = re.compile(
    r"^\s*(?:第\s*" + NUM_PAT + r"\s*[章回话話节節卷]|Chapter\s*\d+|Ch\.?\s*\d+"
    r"|제\s*\d+\s*[화장편]|\d+\s*화|EP\.?\s*\d+|Episode\s*\d+"
    r"|番外|序章|楔子|终章|終章|后记|後記|Prologue|Epilogue)", re.I)


def strip_leading_headings(text):
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if LEAD_RE.match(s) and len(s) <= 80:
            i += 1
            continue
        break
    rest = "\n".join(lines[i:]).strip()
    return rest if rest else text


@app.post("/v1/chat/completions")
async def chat(req: Request):
    if not authorized(req.headers.get("authorization", "")):
        return deny()
    body = await req.json()
    prompt = get_prompt(body)
    tl = target_lang(prompt)
    special = handle_special(prompt, tl)
    if special is not None:
        out, suffix = special, ""
    else:
        text = prompt.split("TEXT:", 1)[1] if "TEXT:" in prompt else prompt
        clean = strip_leading_headings(text.strip())
        out = translate_mode(clean, tl, body.get("model", ""))
        try:
            s_l, o_l = clean.split("\n"), out.split("\n")
            prs = [{"src": s[:300], "out": o[:300]}
                   for s, o in zip(s_l, o_l) if "@" in s or "#" in s]
            if prs:
                LOG.append({"t": int(time.time()),
                            "same_len": len(s_l) == len(o_l),
                            "pairs": prs[:30]})
                del LOG[:-6]
        except Exception:
            pass
        suffix = "\n<<<TERMS>>>"
    return {
        "id": "chatcmpl-gt", "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", "google-translate-free"),
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant",
                                 "content": out + suffix}}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0,
                  "total_tokens": 0},
    }
