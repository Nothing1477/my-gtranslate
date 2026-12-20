import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import time
import urllib.parse
import urllib.request
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def extract_text_and_lang(text):
  target_lang = "ar"
  if "into English" in text or "to English" in text:
    target_lang = "en"

  if "TEXT:" in text:
    clean_text = text.split("TEXT:", 1)[1].strip()
  else:
    clean_text = text
  return clean_text, target_lang


import html

def google_translate_chrome(text, target_lang="ar"):
  if not text.strip():
    return ""

  # تغليف كل فقرة بوسم <p> تماماً كما يفعل المتصفح ليحافظ قوقل على السياق
  paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
  html_payload = "".join([f"<p>{html.escape(p)}</p>" for p in paragraphs])

  sub = "translate"
  domain = "googleapis.com"
  path = "/translate_a/t"
  url = f"https://{sub}.{domain}{path}?client=dict-chrome-ex&sl=auto&tl={target_lang}&format=html"

  data = urllib.parse.urlencode({"q": html_payload}).encode("utf-8")
  req = urllib.request.Request(
      url,
      data=data,
      headers={
          "User-Agent": (
              "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
          ),
          "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
      },
  )
  with urllib.request.urlopen(req, timeout=9) as response:
    result = json.loads(response.read().decode("utf-8"))
    translated_html = ""
    if isinstance(result, list) and len(result) > 0:
      if isinstance(result[0], list):
        translated_html = "".join(
            [item[0] for item in result if item and item[0]]
        )
      else:
        translated_html = str(result[0])

    # استخراج الفقرات المترجمة النظيفة من وسوم HTML
    clean_lines = re.findall(r"<p>(.*?)</p>", translated_html, flags=re.DOTALL)
    if clean_lines:
      return "\n\n".join([html.unescape(line).strip() for line in clean_lines])
    return html.unescape(re.sub(r"<[^>]+>", "", translated_html))

def split_text(text, max_chars=4950):
  paragraphs = text.split("\n")
  chunks = []
  current_chunk = ""

  for p in paragraphs:
    if len(current_chunk) + len(p) + 1 <= max_chars:
      current_chunk += p + "\n"
    else:
      if current_chunk.strip():
        chunks.append(current_chunk.strip())
      if len(p) > max_chars:
        for i in range(0, len(p), max_chars):
          chunks.append(p[i : i + max_chars])
        current_chunk = ""
      else:
        current_chunk = p + "\n"

  if current_chunk.strip():
    chunks.append(current_chunk.strip())
  return chunks


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
  data = await request.json()
  messages = data.get("messages", [])

  user_text = ""
  for msg in reversed(messages):
    if msg.get("role") == "user":
      user_text = msg.get("content", "")
      break

  clean_text, target_lang = extract_text_and_lang(user_text)
  chunks = split_text(clean_text, max_chars=4950)

  loop = asyncio.get_event_loop()
  with ThreadPoolExecutor(max_workers=5) as executor:
    tasks = [
        loop.run_in_executor(
            executor, google_translate_chrome, chunk, target_lang
        )
        for chunk in chunks
    ]
    translated_chunks = await asyncio.gather(*tasks, return_exceptions=True)

  final_parts = []
  for i, res in enumerate(translated_chunks):
    if isinstance(res, Exception):
      final_parts.append(chunks[i])
    else:
      final_parts.append(res)

  final_translation = "\n\n".join(final_parts) + "\n<<<TERMS>>>"

  return {
      "id": "chatcmpl-google-translate",
      "object": "chat.completion",
      "created": int(time.time()),
      "model": "google-translate-free",
      "choices": [{
          "index": 0,
          "message": {"role": "assistant", "content": final_translation},
          "finish_reason": "stop",
      }],
  }


@app.get("/v1/models")
async def list_models():
  return {"data": [{"id": "google-translate-free", "object": "model"}]}


@app.get("/")
async def home():
  return {"status": "Chrome Engine Google Translate Proxy is Running!"}

