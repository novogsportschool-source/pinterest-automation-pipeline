import os
import sys
import re
import json
import time
import random
import logging
import threading
import asyncio
import uuid
import hashlib
from typing import List, Dict, Any, Optional, Set
from io import BytesIO
from urllib.parse import quote
from dataclasses import dataclass

import httpx
import pandas as pd
from PIL import Image
import boto3
from botocore.config import Config
from dotenv import load_dotenv
from playwright.async_api import async_playwright, Page

try:
    import pytesseract
except ImportError:
    pytesseract = None

# Загружаем ключи из .env
load_dotenv()

# Настройки Supabase
SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_SERVICE_KEY = os.getenv('SUPABASE_SERVICE_KEY')

if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
    print("❌ ОШИБКА: Не найдены ключи Supabase в .env файле!")
    sys.exit(1)

SUPABASE_REST_BASE = SUPABASE_URL.rstrip('/') + '/rest/v1'

# Настройки Cloudflare R2
s3 = boto3.client(
    's3',
    endpoint_url=os.getenv("R2_ENDPOINT"),
    aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
    config=Config(signature_version='s3v4')
)
R2_BUCKET = os.getenv("R2_BUCKET_NAME")

# Настройки парсера
MIN_WIDTH = 400
MIN_HEIGHT = 0
MAX_ASPECT_RATIO = 3.0
MIN_ASPECT_RATIO = 0.3
CONCURRENCY_DEFAULT = 4
REQUEST_TIMEOUT = 30
MIN_DELAY = 1.0
MAX_DELAY = 2.5
MAX_RETRIES = 3

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s',
                    handlers=[logging.StreamHandler(), logging.FileHandler('cf_scraper.log', encoding='utf-8')])
logger = logging.getLogger('cf_scraper')


@dataclass
class KeywordStats:
    keyword: str
    found: int = 0
    inserted: int = 0
    too_small: int = 0
    duplicates: int = 0
    unreachable: int = 0
    invalid_format: int = 0
    bad_aspect: int = 0
    no_image_url: int = 0
    activity: str = 'в очереди...'

    @property
    def total_rejected(self) -> int:
        return self.too_small + self.duplicates + self.unreachable + self.invalid_format + self.bad_aspect + self.no_image_url

    @property
    def acceptance_rate(self) -> float:
        if self.found == 0: return 0.0
        return (self.inserted / self.found) * 100


def clean_text(s: Optional[str]) -> str:
    if not s: return ''
    t = str(s).replace('\r', ' ').replace('\n', ' ').strip()
    return re.sub(r'\s{2,}', ' ', t).strip()


def slugify(keyword: str) -> str:
    s = keyword.lower()
    s = re.sub(r'[^a-z0-9]', '_', s)
    s = re.sub(r'_+', '_', s).strip('_')
    return s or 'products'


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def supabase_headers() -> Dict[str, str]:
    return {'apikey': SUPABASE_SERVICE_KEY, 'Authorization': f'Bearer {SUPABASE_SERVICE_KEY}',
            'Content-Type': 'application/json', 'Accept': 'application/json'}


async def supabase_check_exists(client: httpx.AsyncClient, product_url: str) -> bool:
    """Проверяем, есть ли товар в ГЛАВНОЙ ТАБЛИЦЕ pins"""
    params = {'select': 'id', 'source_url': f'eq.{product_url}'}
    try:
        r = await client.get(f'{SUPABASE_REST_BASE}/pins', headers=supabase_headers(), params=params,
                             timeout=REQUEST_TIMEOUT)
        return len(r.json()) > 0 if r.status_code == 200 else False
    except:
        return False


async def supabase_insert(client: httpx.AsyncClient, row: Dict[str, Any]) -> Optional[Any]:
    headers = supabase_headers().copy()
    headers['Prefer'] = 'resolution=ignore-duplicates,return=representation'
    try:
        r = await client.post(f'{SUPABASE_REST_BASE}/pins', headers=headers, json=row, timeout=REQUEST_TIMEOUT)
        if r.status_code in [200, 201]:
            return r.json()
        else:
            logger.error(f"❌ ОШИБКА БД (Pins): Код {r.status_code} -> {r.text}")
            return None
    except Exception as e:
        logger.error(f"❌ СИСТЕМНАЯ ОШИБКА Supabase: {e}")
        return None


def upload_to_r2(image_bytes: bytes, file_name: str) -> str:
    r2_path = f"cf_parsed/{file_name}"
    s3.put_object(Bucket=R2_BUCKET, Key=r2_path, Body=image_bytes, ContentType='image/jpeg')
    return r2_path


def validate_image_size(image_bytes: bytes, stats: KeywordStats) -> Optional[tuple]:
    try:
        with Image.open(BytesIO(image_bytes)) as im:
            w, h = im.size
            if w < MIN_WIDTH:
                stats.too_small += 1
                return None
            aspect = w / h if h > 0 else 0
            if aspect < MIN_ASPECT_RATIO or aspect > MAX_ASPECT_RATIO:
                stats.bad_aspect += 1
                return None
            return (w, h)
    except:
        stats.invalid_format += 1
        return None


async def extract_product_data(page: Page, product_url: str) -> Dict[str, Any]:
    title = description = image_url = ''
    try:
        await page.goto(product_url, timeout=60000)

        try:
            await page.wait_for_function(
                "() => document.querySelector('h1') !== null || document.querySelector('img') !== null",
                timeout=60000
            )
        except Exception:
            pass

        await asyncio.sleep(3.0)
        await page.evaluate("window.scrollBy(0, document.body.scrollHeight / 2)")
        await asyncio.sleep(2.0)

        html_content = await page.content()

        next_data_match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.+?)</script>', html_content)
        if next_data_match:
            try:
                json_data = json.loads(next_data_match.group(1))
                json_str = json.dumps(json_data)
                urls = re.findall(r'https://[^"\'\s]+(?:product|uploads|graphics)[^"\'\s]+\.(?:jpg|jpeg|png|webp)',
                                  json_str)
                if urls:
                    image_url = urls[0]
            except:
                pass

        if not image_url:
            og_match = re.search(r'property="og:image"\s+content="([^"]+)"', html_content)
            if og_match:
                image_url = og_match.group(1)

        if not image_url:
            potential_urls = re.findall(r'https://[^"\'\s]+(?:product|image|preview)[^"\'\s]+\.(?:jpg|jpeg|png|webp)',
                                        html_content)
            if potential_urls:
                image_url = potential_urls[0]

        h1 = page.locator('h1')
        if await h1.count() > 0:
            title = await h1.first.inner_text()

        return {
            'title': clean_text(title),
            'description': '',
            'image_url': image_url or ''
        }
    except Exception as e:
        logger.debug(f'Ошибка парсинга {product_url}: {e}')
        return {}


async def process_product_worker(semaphore: asyncio.Semaphore, client_http: httpx.AsyncClient, page_factory,
                                 product_url: str, keyword: str, stats: KeywordStats, seen_local: Set[str],
                                 results_acc: List[Dict[str, Any]], enable_ocr: bool):
    async with semaphore:
        try:
            # Проверка дублей в таблице pins
            if product_url in seen_local or await supabase_check_exists(client_http, product_url):
                seen_local.add(product_url)
                stats.duplicates += 1
                return

            page = await page_factory()
            data = await extract_product_data(page, product_url)
            image_url = data.get('image_url', '')

            image_bytes = None
            if image_url and image_url not in seen_local:
                for attempt in range(MAX_RETRIES):
                    try:
                        resp = await page.goto(image_url, timeout=REQUEST_TIMEOUT * 1000)
                        if resp and resp.ok:
                            image_bytes = await resp.body()
                            break
                    except Exception:
                        await asyncio.sleep(0.4 * (attempt + 1))

            try:
                await page.close()
            except:
                pass

            if not image_url:
                stats.no_image_url += 1
                return

            if not image_bytes:
                stats.unreachable += 1
                return

            size_result = validate_image_size(image_bytes, stats)
            if not size_result: return

            w, h = size_result
            sha = sha256_hex(image_url)

            # Загружаем в R2
            file_name = f"{uuid.uuid4().hex[:12]}.jpg"
            r2_path = upload_to_r2(image_bytes, file_name)

            ocr_text = ''
            if enable_ocr and pytesseract:
                try:
                    with Image.open(BytesIO(image_bytes)) as im:
                        ocr_text = clean_text(pytesseract.image_to_string(im.convert('RGB')))
                except:
                    pass

            # ФОРМИРУЕМ СТРОКУ ПОД ТАБЛИЦУ PINS
            row = {
                'source_url': product_url,
                'source_image_url': image_url,
                'category': keyword,
                'keywords': [keyword],
                'original_path': r2_path,
                'seo_title': data.get('title', '')[:200],
                'seo_description': data.get('description', '')[:1000],
                'status': 'new',
                'sha256': sha,
                'width': w,
                'height': h,
                'alt_text': data.get('title', ''),
                'ocr_text': ocr_text
            }

            ins = await supabase_insert(client_http, row)
            if ins is not None:
                seen_local.add(product_url)
                seen_local.add(image_url)
                results_acc.append(row)
                stats.inserted += 1
                stats.activity = f'✓ Загружено'
            else:
                stats.duplicates += 1

        except Exception as e:
            logger.debug(f'Ошибка обработки {product_url}: {e}')


async def collect_product_urls(context, keyword: str, limit: Optional[int], stats: KeywordStats) -> List[str]:
    page = await context.new_page()
    urls = set()
    try:
        search_url = f'https://www.creativefabrica.com/search/?query={quote(keyword)}'
        await page.goto(search_url, timeout=120000, wait_until='domcontentloaded')
        no_change_count = 0

        while True:
            arr = await page.evaluate(
                "() => Array.from(document.querySelectorAll('a')).map(a => a.href).filter(h => h && (h.includes('/product/') || h.includes('/font/')) && !h.includes('#') && !h.includes('review'))"
            )
            before = len(urls)
            for u in arr: urls.add(u.split('?', 1)[0])

            if len(urls) > before:
                no_change_count = 0
                stats.found = len(urls)
                stats.activity = f'собрано {len(urls)} товаров...'
            else:
                no_change_count += 1

            await page.evaluate('() => window.scrollBy(0, document.body.scrollHeight)')
            await asyncio.sleep(random.uniform(MIN_DELAY, MAX_DELAY))

            if limit and len(urls) >= limit: break
            if no_change_count >= 12: break

        return list(urls)
    finally:
        await page.close()


def print_status(all_stats: Dict[str, KeywordStats]):
    os.system('cls' if os.name == 'nt' else 'clear')
    print('=' * 100)
    print('                   CREATIVE FABRICA PRO SCRAPER 🎨 (R2 + Supabase PINS)')
    for kw, stats in all_stats.items():
        acc = f'{stats.acceptance_rate:.1f}%' if stats.found > 0 else '0%'
        print(f'🛒 {kw[:30]:30} | Найдено: {stats.found:4d} | Сохранено: {stats.inserted:4d} | Успех: {acc:6}')
        print(
            f'   БРАК: {stats.total_rejected:4d} (Не скачалось: {stats.unreachable}, Маленькие: {stats.too_small}, Дубли: {stats.duplicates}, Нет фото: {stats.no_image_url})')
        print(f'   Статус: {stats.activity}')
    print('=' * 100)


async def run(keywords: List[str], workers: int, enable_ocr: bool, limit: Optional[int]):
    all_stats = {kw: KeywordStats(keyword=kw) for kw in keywords}

    def status_loop():
        while True:
            print_status(all_stats)
            time.sleep(2)

    threading.Thread(target=status_loop, daemon=True).start()

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client_http:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=False)
            context = await browser.new_context(viewport={'width': 1920, 'height': 1080})

            # Маскируем парсер
            await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            for kw in keywords:
                stats = all_stats[kw]
                stats.activity = 'сбор URL...'
                product_urls = await collect_product_urls(context, kw, limit, stats)

                stats.activity = 'обработка товаров...'
                semaphore = asyncio.Semaphore(workers)
                seen_local = set()
                results_acc = []
                tasks = []

                async def page_factory():
                    return await context.new_page()

                target_urls = product_urls[:limit] if limit else product_urls
                for url in target_urls:
                    task = asyncio.create_task(
                        process_product_worker(semaphore, client_http, page_factory, url, kw, stats, seen_local,
                                               results_acc, enable_ocr)
                    )
                    tasks.append(task)

                await asyncio.gather(*tasks)
                stats.activity = '✓ завершено'

                # Выгрузка в Excel для контроля
                if results_acc:
                    df = pd.DataFrame(results_acc)
                    # Корректно сохраняем массивы (keywords) в Excel
                    if 'keywords' in df.columns:
                        df['keywords'] = df['keywords'].apply(lambda x: ', '.join(x) if isinstance(x, list) else x)
                    df.to_excel(f'pins_{slugify(kw)}.xlsx', index=False)

            try:
                await context.close()
            except:
                pass

            print_status(all_stats)
            await browser.close()


def main():
    print('====================================================================================================')
    kws_line = input('Запросы через запятую (например: kids, fonts): ').strip()
    if not kws_line: return

    keywords = [k.strip() for k in kws_line.split(',') if k.strip()]
    w_input = input(f'Количество потоков [{CONCURRENCY_DEFAULT}]: ').strip()
    workers = int(w_input) if w_input.isdigit() else CONCURRENCY_DEFAULT

    ans_ocr = input('Включить OCR (распознавание текста)? [y/N]: ').strip().lower()
    enable_ocr = ans_ocr in ['y', 'yes', 'д']

    l_input = input('Лимит товаров (Enter = без лимита): ').strip()
    limit = int(l_input) if l_input.isdigit() else None

    try:
        asyncio.run(run(keywords, workers, enable_ocr, limit))
    except KeyboardInterrupt:
        print('\n⚠ Прервано пользователем')


if __name__ == '__main__':
    main()