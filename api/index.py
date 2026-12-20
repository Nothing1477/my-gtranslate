import re
import time
import urllib.parse
import urllib.request
import json
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def clean_prompt(text):
  # إزالة تعليمات التطبيق الإنجليزية وأخذ نص الرواية فقط
  markers = [
      "Original text:",
      "Text to translate:",
      "Chapter text:",
      "Source text:",
  ]
  for marker in markers:
    if marker in text:
      return text.split(marker, 1)[1].strip()

  # إذا كان النص يبدأ بتعليمات قواعد (Rules:) نفصلها ونأخذ ما بعدها
  if "You are a professional" in text and "\n\n" in text:
    parts = text.split("\n\n")
    # تخطي الفقرات التي تحتوي على تعليمات إنجليزية
    story_parts = [
        p
        for p in parts
        if not p.strip().startswith(
            ("You are a", "Rules:", "-", "Translate", "Output")
        )
    ]
    if story_parts:
      return "\n\n".join(story_parts).strip()
  return text


def google_translate_direct(text, target_lang="ar"):
  url = "https://googleapis.com"
  params = {
      "client": "gtx",
      "sl": "auto",
      "tl": target_lang,
      "dt": "t",
      "q": text,
  }
  full_url = f"{url}?{urllib.parse.urlencode(params)}"
  req = urllib.request.Request(full_url, headers={"User-Agent": "Mozilla/5.0"})
  with urllib.request.urlopen(req, timeout=10) as response:
    result = json.loads(response.read().decode("utf-8"))
    return "".join([sentence[0] for sentence in result[0] if sentence[0]])


def split_text(text, max_chars=4500):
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

  # تنظيف النص من تعليمات التطبيق
  clean_text = clean_prompt(user_text)

  chunks = split_text(clean_text, max_chars=4500)
  translated_chunks = []

  for chunk in chunks:
    if not chunk.strip():
      continue
    try:
      translated = google_translate_direct(chunk, target_lang="ar")
      translated_chunks.append(translated)
    except Exception as e:
      translated_chunks.append(f"[خطأ: {str(e)}]\n{chunk}")

  final_translation = "\n\n".join(translated_chunks)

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
  return {"status": "Google Translate Direct Proxy is Running!"}
