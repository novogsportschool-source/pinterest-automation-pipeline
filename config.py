"""
config.py — Все настройки (v4.0 Pinterest Pipeline).
"""

import os
from dotenv import load_dotenv

# ⚠️ САМОЕ ВАЖНОЕ: Заставляем Питон прочитать ключи из файла .env
load_dotenv()

# ─── RunPod ───
# Используем os.getenv, чтобы скрипт не падал с ошибкой при запуске
RUNPOD_API_KEY = os.getenv("RUNPOD_API_KEY", "")
RUNPOD_ENDPOINT_ID = os.getenv("RUNPOD_ENDPOINT_ID", "")
RUNPOD_BASE_URL = f"https://api.runpod.ai/v2/{RUNPOD_ENDPOINT_ID}"

# ─── Telegram ───
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USERS = os.getenv("ALLOWED_USERS", "")

# ─── Ollama ───
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct-q4_K_M")

# ─── Supabase ───
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")

# ─── Pinterest API ───
PINTEREST_ACCESS_TOKEN = os.getenv("PINTEREST_ACCESS_TOKEN", "")

# ─── PostgreSQL (для локальной истории бота) ───
DB_HOST = os.getenv("DB_HOST", "postgres")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "factory")
DB_USER = os.getenv("DB_USER", "factory")
DB_PASS = os.getenv("POSTGRES_PASSWORD", "changeme")

# ─── Таймауты ───
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "4"))
MAX_POLL_TIME = int(os.getenv("MAX_POLL_TIME", "900"))

# ─── Параметры генерации ───
DEFAULT_IMAGE_WIDTH = 1024
DEFAULT_IMAGE_HEIGHT = 1536  # 2:3 для Pinterest!
DEFAULT_IMAGE_STEPS = 4
DEFAULT_IMAGE_CFG = 1.0

DEFAULT_VIDEO_WIDTH = 832
DEFAULT_VIDEO_HEIGHT = 1216  # ~2:3 для Pinterest
DEFAULT_VIDEO_FRAMES = 81   # ~5 сек при 16fps
DEFAULT_VIDEO_STEPS = 30
DEFAULT_VIDEO_CFG = 5.0
DEFAULT_VIDEO_FPS = 16