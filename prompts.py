"""
prompts.py — Шаблоны промптов для каждого этапа пайплайна.

Центральное место для всех промптов — легко менять и тестировать.
"""

# ═══════════════════════════════════════════
# OLLAMA: Генерация описания + промптов
# ═══════════════════════════════════════════

DESCRIBE_AND_GENERATE_PROMPT = """You are an expert Pinterest content creator and AI prompt engineer.

You are given a Pinterest pin from the "{category}" category.
Original title: "{title}"
Original description: "{description}"

Your task is to create content for a NEW, unique video pin. Generate ALL of the following:

1. IMAGE_PROMPT: A detailed prompt for AI image generation (FLUX.2). 
   Create a SIMILAR but UNIQUE design. Keep the same style/theme but change details.
   Be specific: colors, composition, lighting, textures.
   For fonts: describe a beautiful typography display with different fonts.
   Max 200 words. English only.

2. VIDEO_PROMPT: A prompt for AI video generation (Wan2.2 Image-to-Video).
   Describe subtle motion: gentle camera movement, particles, light effects.
   Keep it elegant and eye-catching for Pinterest.
   Max 100 words. English only.

3. SEO_TITLE: A catchy Pinterest title. Max 80 chars. English.
   Include relevant keywords naturally.

4. SEO_DESCRIPTION: A Pinterest description with hashtags. 2-3 sentences + 5-10 hashtags.
   Max 400 chars. English.

Format your response EXACTLY like this (keep the labels):
IMAGE_PROMPT: [your prompt here]
VIDEO_PROMPT: [your prompt here]
SEO_TITLE: [your title here]
SEO_DESCRIPTION: [your description here]
"""


# ═══════════════════════════════════════════
# Парсинг ответа Ollama
# ═══════════════════════════════════════════

def parse_llm_response(text: str, category: str = "") -> dict:
    """Парсит ответ LLM и извлекает промпты."""
    result = {
        "image_prompt": f"beautiful {category} design, professional, high quality, 4k",
        "video_prompt": f"elegant {category} with gentle motion and light particles",
        "seo_title": f"Beautiful {category.title()} Design",
        "seo_description": f"Discover amazing {category} designs #{category} #design #creative",
    }

    for line in text.split("\n"):
        line = line.strip()
        upper = line.upper()
        
        if upper.startswith("IMAGE_PROMPT:"):
            result["image_prompt"] = line.split(":", 1)[1].strip()
        elif upper.startswith("VIDEO_PROMPT:"):
            result["video_prompt"] = line.split(":", 1)[1].strip()
        elif upper.startswith("SEO_TITLE:"):
            result["seo_title"] = line.split(":", 1)[1].strip()[:100]
        elif upper.startswith("SEO_DESCRIPTION:"):
            result["seo_description"] = line.split(":", 1)[1].strip()[:500]

    return result


# ═══════════════════════════════════════════
# Дефолтные промпты по категориям
# ═══════════════════════════════════════════

CATEGORY_DEFAULTS = {
    "fonts": {
        "image_style": "elegant typography display, beautiful font showcase, minimalist design, soft gradient background, professional layout",
        "video_style": "gentle zoom in with floating light particles, subtle text shimmer effect, cinematic",
    },
    "templates": {
        "image_style": "modern design template, clean layout, professional color palette, graphic design showcase",
        "video_style": "smooth camera pan across the design, subtle parallax effect, elegant transition",
    },
    "logos": {
        "image_style": "professional logo design, minimal background, centered composition, brand identity",
        "video_style": "3D rotation reveal, light reflection on surface, premium feel",
    },
}

def get_category_style(category: str) -> dict:
    """Получить стиль по умолчанию для категории."""
    return CATEGORY_DEFAULTS.get(category, CATEGORY_DEFAULTS["fonts"])
