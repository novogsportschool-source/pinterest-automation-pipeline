# Pinterest Content Factory Pipeline 🚀

Профессиональный контент-пайплайн для автоматизации создания и публикации уникальных видео-пинов. Система объединяет ИИ-агентов для анализа, генерации и анимирования контента.

## 🛠 Технологический стек
* **Orchestration:** Python (Asyncio)
* **Web Scraping:** Playwright (Chromium)
* **AI Generation:** FLUX.2 (Image) & Wan2.2 I2V (Video) через RunPod API
* **LLM Logic:** Ollama (Qwen 2.5) для генерации промптов и SEO-текстов
* **Cloud Infrastructure:** Supabase (Database) & Cloudflare R2 (Storage)

## 🏗 Архитектура
1. **Scraper:** Сбор данных с Creative Fabrica и валидация изображений.
2. **Describe Stage:** Анализ оригинала и генерация уникальных ИИ-промптов.
3. **Image Stage:** Создание уникального изображения на базе Flux.
4. **Video Stage:** Оживление картинки в видео (Image-to-Video).