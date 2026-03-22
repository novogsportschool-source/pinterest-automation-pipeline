"""
orchestrator.py — Полный пайплайн Pinterest контент-фабрики.

Этапы:
1. describe  — описание оригинала через Ollama → промпты
2. image     — уникализация через FLUX.2 → новая картинка
3. video     — оживление через Wan2.2 I2V → видео
4. ready     — подготовка к публикации

Каждый этап обрабатывает пины с соответствующим статусом.
Можно запускать весь пайплайн или отдельные этапы.
"""

import asyncio
import base64
import logging
import time
import httpx

import supabase_client as sb
import runpod_client as rp
from prompts import DESCRIBE_AND_GENERATE_PROMPT, parse_llm_response, get_category_style
from config import OLLAMA_URL, OLLAMA_MODEL

logger = logging.getLogger("orchestrator")


# ═══════════════════════════════════════════
# ЭТАП 1: Описание + генерация промптов
# ═══════════════════════════════════════════

async def stage_describe(pin_id: str) -> dict:
    """
    Берёт оригинальный пин → генерирует промпты через Ollama.
    Статус: new → described
    """
    pins = await sb.db_select("pins", f"id=eq.{pin_id}")
    if not pins:
        return {"error": "Pin not found"}
    pin = pins[0]

    t0 = time.time()
    await sb.log_event(pin_id, "describe", "start")

    try:
        # Формируем промпт для Ollama
        prompt = DESCRIBE_AND_GENERATE_PROMPT.format(
            category=pin.get("category", "design"),
            title=pin.get("seo_title", ""),
            description=pin.get("seo_description", ""),
        )

        # Вызываем Ollama
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(
                f"{OLLAMA_URL}/api/generate",
                json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False},
            )
            r.raise_for_status()
            llm_text = r.json().get("response", "")

        # Парсим ответ
        generated = parse_llm_response(llm_text, pin.get("category", "design"))

        # Сохраняем
        await sb.update_pin(pin_id,
            image_prompt=generated["image_prompt"],
            video_prompt=generated["video_prompt"],
            seo_title=generated["seo_title"],
            seo_description=generated["seo_description"],
            status="described",
        )

        dt = time.time() - t0
        await sb.log_event(pin_id, "describe", "done", duration=dt)
        logger.info(f"[describe] {pin_id} done in {dt:.1f}s")
        return generated

    except Exception as e:
        await sb.update_pin(pin_id, error_message=str(e))
        await sb.log_event(pin_id, "describe", "error", str(e))
        logger.error(f"[describe] {pin_id} failed: {e}")
        return {"error": str(e)}


# ═══════════════════════════════════════════
# ЭТАП 2: Уникализация картинки (FLUX.2)
# ═══════════════════════════════════════════

async def stage_image(pin_id: str) -> dict:
    """
    Генерирует уникальное изображение через FLUX.2.
    Статус: described → image_done
    """
    pins = await sb.db_select("pins", f"id=eq.{pin_id}")
    if not pins:
        return {"error": "Pin not found"}
    pin = pins[0]

    if not pin.get("image_prompt"):
        return {"error": "No image_prompt — run describe first"}

    t0 = time.time()
    await sb.log_event(pin_id, "image", "start")

    try:
        # Отправляем на RunPod
        result, job_id = await rp.run_task({
            "task_type": "image",
            "prompt": pin["image_prompt"],
            "width": 1024,
            "height": 1536,  # 2:3 — оптимально для Pinterest!
            "num_inference_steps": 4,
            "guidance_scale": 1.0,
        })

        if "error" in result:
            raise Exception(result["error"])

        # Декодируем и сохраняем в Supabase
        image_bytes = base64.b64decode(result["data"])
        file_path = f"{pin.get('category', 'general')}/{pin_id[:12]}.png"
        
        public_url = await sb.upload_file("generated", file_path, image_bytes, "image/png")

        await sb.update_pin(pin_id,
            generated_image_path=file_path,
            image_job_id=job_id,
            status="image_done",
        )

        dt = time.time() - t0
        await sb.log_event(pin_id, "image", "done", duration=dt)
        logger.info(f"[image] {pin_id} done in {dt:.1f}s")
        return {"image_url": public_url}

    except Exception as e:
        await sb.update_pin(pin_id, error_message=str(e))
        await sb.log_event(pin_id, "image", "error", str(e))
        logger.error(f"[image] {pin_id} failed: {e}")
        return {"error": str(e)}


# ═══════════════════════════════════════════
# ЭТАП 3: Оживление в видео (Wan2.2 I2V)
# ═══════════════════════════════════════════

async def stage_video(pin_id: str) -> dict:
    """
    Анимирует картинку в видео через Wan2.2 I2V.
    Статус: image_done → video_done
    """
    pins = await sb.db_select("pins", f"id=eq.{pin_id}")
    if not pins:
        return {"error": "Pin not found"}
    pin = pins[0]

    if not pin.get("generated_image_path"):
        return {"error": "No generated image — run image stage first"}

    t0 = time.time()
    await sb.log_event(pin_id, "video", "start")

    try:
        # Скачиваем сгенерированную картинку
        image_bytes = await sb.download_file("generated", pin["generated_image_path"])
        image_b64 = base64.b64encode(image_bytes).decode()

        # Отправляем на RunPod (Image-to-Video)
        result, job_id = await rp.run_task({
            "task_type": "i2v",  # Image-to-Video!
            "image_base64": image_b64,
            "prompt": pin.get("video_prompt", "gentle motion with light particles"),
            "width": 832,
            "height": 1216,    # ~2:3 для Pinterest
            "num_frames": 81,  # ~5 секунд при 16fps
            "num_inference_steps": 30,
            "guidance_scale": 5.0,
            "fps": 16,
        })

        if "error" in result:
            raise Exception(result["error"])

        # Сохраняем видео
        video_bytes = base64.b64decode(result["data"])
        file_path = f"{pin.get('category', 'general')}/{pin_id[:12]}.mp4"
        
        await sb.upload_file("videos", file_path, video_bytes, "video/mp4")

        await sb.update_pin(pin_id,
            video_path=file_path,
            video_job_id=job_id,
            status="video_done",
        )

        dt = time.time() - t0
        await sb.log_event(pin_id, "video", "done", duration=dt)
        logger.info(f"[video] {pin_id} done in {dt:.1f}s")
        return {"video_path": file_path}

    except Exception as e:
        await sb.update_pin(pin_id, error_message=str(e))
        await sb.log_event(pin_id, "video", "error", str(e))
        logger.error(f"[video] {pin_id} failed: {e}")
        return {"error": str(e)}


# ═══════════════════════════════════════════
# ЭТАП 4: Пометить как готовый
# ═══════════════════════════════════════════

async def stage_ready(pin_id: str) -> dict:
    """Помечает пин как готовый к публикации."""
    await sb.update_pin(pin_id, status="ready")
    await sb.log_event(pin_id, "ready", "done")
    return {"status": "ready"}


# ═══════════════════════════════════════════
# ПОЛНЫЙ ПАЙПЛАЙН
# ═══════════════════════════════════════════

async def process_pin(pin_id: str) -> dict:
    """
    Провести один пин через ВЕСЬ пайплайн:
    describe → image → video → ready
    """
    results = {}

    logger.info(f"=== Pipeline start: {pin_id} ===")

    # Этап 1: Описание
    r = await stage_describe(pin_id)
    results["describe"] = r
    if "error" in r:
        return results

    # Этап 2: Картинка
    r = await stage_image(pin_id)
    results["image"] = r
    if "error" in r:
        return results

    # Этап 3: Видео
    r = await stage_video(pin_id)
    results["video"] = r
    if "error" in r:
        return results

    # Этап 4: Готов
    await stage_ready(pin_id)
    results["status"] = "ready"

    logger.info(f"=== Pipeline done: {pin_id} ===")
    return results


async def process_batch(limit: int = 5) -> list:
    """Обработать пакет новых пинов."""
    new_pins = await sb.get_pins_by_status("new", limit=limit)
    results = []

    for pin in new_pins:
        r = await process_pin(pin["id"])
        results.append({"pin_id": pin["id"], **r})

    return results


async def resume_pipeline(limit: int = 10):
    """
    Возобновить обработку — подхватывает пины на любом этапе.
    Полезно после сбоев.
    """
    # Описание
    for pin in await sb.get_pins_by_status("new", limit):
        await stage_describe(pin["id"])

    # Картинки
    for pin in await sb.get_pins_by_status("described", limit):
        await stage_image(pin["id"])

    # Видео
    for pin in await sb.get_pins_by_status("image_done", limit):
        await stage_video(pin["id"])

    # Готовность
    for pin in await sb.get_pins_by_status("video_done", limit):
        await stage_ready(pin["id"])


# Запуск из командной строки
if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)

    if "--batch" in sys.argv:
        asyncio.run(process_batch())
    elif "--resume" in sys.argv:
        asyncio.run(resume_pipeline())
    else:
        print("Usage:")
        print("  python orchestrator.py --batch    Process new pins")
        print("  python orchestrator.py --resume   Resume incomplete pins")
