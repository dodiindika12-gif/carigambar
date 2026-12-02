"""Product copy, ingredients, and usage extractor + Indonesian generator (Shopify, Guardian, INCI Decoder, 9Router/OpenAI/Gemini)."""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx

from backend.fast_search import (
    _fetch_shopify_catalog,
    _resolve_shopify_store_url,
    is_confident_product_match,
)
from backend.image_tools import DEFAULT_USER_AGENT
from backend.query_cleaner import clean_product_query

GUARDIAN_TEXT_QUERY = """
query SearchProductText($search: String!, $pageSize: Int!) {
  products(search: $search, pageSize: $pageSize) {
    items {
      name
      sku
      short_description { html }
      description { html }
    }
  }
}
"""

KNOWN_INGREDIENT_ROLES: list[tuple[tuple[str, ...], str, str]] = [
    (("niacinamide", "vitamin b3"), "Niacinamide", "Membantu mencerahkan kulit kusam, meratakan warna kulit, dan mengontrol minyak berlebih."),
    (("5x ceramide", "ceramide np", "ceramide ap", "ceramide eop", "ceramide"), "Ceramide", "Membantu memperkuat lapisan pelindung kulit (skin barrier) dan menjaga kelembapan alami kulit."),
    (("centella asiatica", "centella", "cica", "madecassoside", "asiaticoside"), "Centella Asiatica", "Membantu menenangkan kulit sensitif, meredakan kemerahan, dan mendukung pemulihan skin barrier."),
    (("sodium hyaluronate", "hyaluronic", "hyaluron"), "Hyaluronic Acid", "Membantu menghidrasi kulit secara intensif dan menjaga elastisitas agar tetap terasa kenyal."),
    (("panthenol", "provitamin b5", "vitamin b5", "d-panthenol", "b5"), "Panthenol (Provitamin B5)", "Menjaga kelembapan, menenangkan kulit yang terasa kering, dan membantu menutrisi skin barrier."),
    (("salicylic acid", "bha", "betaine salicylate"), "Salicylic Acid (BHA)", "Membantu membersihkan pori-pori tersumbat, mengurangi sebum berlebih, dan merawat kulit berjerawat."),
    (("glycolic acid", "aha", "mandelic acid"), "AHA (Glycolic/Mandelic Acid)", "Membantu mengeksfoliasi sel kulit mati secara lembut sehingga tekstur kulit tampak lebih halus dan cerah."),
    (("lactic acid",), "Lactic Acid", "AHA lembut yang membantu mengangkat sel kulit mati sekaligus menjaga kelembapan kulit."),
    (("gluconolactone", "lactobionic", "pha"), "PHA", "Eksfoliator lembut yang membantu menghaluskan tekstur kulit tanpa mudah menimbulkan rasa perih."),
    (("3-o-ethyl ascorbic", "ascorbic", "vitamin c", "vita c"), "Vitamin C", "Antioksidan yang membantu mencerahkan kulit kusam dan membantu menyamarkan noda hitam."),
    (("symwhite 377", "symwhite", "phenylethyl resorcinol"), "SymWhite 377", "Membantu mencerahkan noda hitam dan meratakan warna kulit tampak lebih bercahaya."),
    (("tranexamic",), "Tranexamic Acid", "Membantu menyamarkan noda gelap, bekas jerawat, dan meratakan rona kulit."),
    (("alpha arbutin", "arbutin"), "Alpha Arbutin", "Membantu mencerahkan flek atau bekas jerawat dan menjaga rona kulit tetap merata."),
    (("retinol", "retinal", "hydroxypinacolone retinoate", "hpr"), "Retinol / Retinoid", "Membantu mempercepat regenerasi sel kulit, menghaluskan tekstur, dan menyamarkan garis halus."),
    (("bakuchiol",), "Bakuchiol", "Alternatif lembut nabati untuk membantu merawat kekencangan dan kehalusan tekstur kulit."),
    (("peptide", "palmitoyl", "acetyl hexapeptide", "copper tripeptide"), "Peptide", "Membantu menjaga kekencangan, elastisitas, dan membantu merawat tampilan kulit atau helai rambut lebih sehat."),
    (("tea tree", "melaleuca"), "Tea Tree Oil", "Membantu menenangkan jerawat serta menjaga kebersihan pori dari bakteri penyebab komedo."),
    (("mugwort", "artemisia"), "Mugwort Extract", "Membantu menenangkan kemerahan serta merawat kulit sensitif dan rentan berjerawat."),
    (("snail secretion filtrate", "snail mucin"), "Snail Secretion Filtrate", "Membantu menghidrasi mendalam, menenangkan kulit iritasi ringan, dan mendukung perbaikan tekstur kulit."),
    (("propolis",), "Propolis Extract", "Kaya antioksidan untuk membantu menutrisi, menenangkan, dan menjaga kilau sehat alami kulit."),
    (("blueberry", "vaccinium"), "Blueberry Extract", "Kaya antioksidan yang membantu melindungi kulit dari radikal bebas sekaligus menjaga kesegaran kulit."),
    (("pomegranate", "punica granatum"), "Pomegranate Extract", "Ekstrak buah delima tinggi antioksidan untuk membantu merawat kecerahan dan kekenyalan kulit."),
    (("kiwi",), "Kiwi Extract", "Membantu menjaga kesegaran kulit dan mendukung perawatan kulit berjerawat agar tampak lebih bersih."),
    (("yuja", "yuzu", "tangerine", "citrus"), "Citrus / Tangerine Extract", "Membantu menyegarkan dan mendukung tampilan kulit agar tampak lebih cerah merata."),
    (("green tea", "camellia sinensis"), "Green Tea Extract", "Antioksidan yang membantu menenangkan kulit dan membantu mengontrol minyak berlebih."),
    (("aloe", "aloe barbadensis"), "Aloe Vera Extract", "Membantu memberikan hidrasi ringan dan rasa sejuk untuk menenangkan kulit."),
    (("licorice", "glycyrrhiza"), "Licorice Extract", "Membantu menenangkan kulit kemerahan dan mendukung pencerahan kulit secara lembut."),
    (("chamomile", "bisabolol"), "Chamomile / Bisabolol", "Membantu meredakan rasa tidak nyaman atau kemerahan pada kulit sensitif."),
    (("squalane",), "Squalane", "Emolien ringan yang membantu mengunci kelembapan kulit tanpa terasa berat atau berminyak."),
    (("allantoin",), "Allantoin", "Membantu menenangkan kulit yang teriritasi ringan dan menjaga kulit tetap terasa lembut."),
    (("glycerin", "betaine", "trehalose"), "Glycerin / Betaine", "Humektan yang membantu menarik dan mempertahankan kadar air di kulit sepanjang hari."),
    (("lavender", "lavandula"), "Lavender Water", "Membantu menenangkan kulit sensitif dan memberikan kesegaran saat pemakaian."),
    (("glutathione",), "Glutathione", "Antioksidan yang membantu mencerahkan kulit dan menjaga tampilan kulit tetap merata."),
    (("kojic acid",), "Kojic Acid", "Membantu menyamarkan noda hitam dan membuat warna kulit tampak lebih cerah."),
    (("azelaic",), "Azelaic Acid", "Membantu merawat kulit kemerahan, bekas jerawat, dan meratakan tekstur kulit."),
    (("collagen", "hydrolyzed collagen"), "Collagen", "Membantu menjaga kelembapan dan kekenyalan kulit agar terasa lebih halus."),
    (("shea butter", "butyrospermum parkii"), "Shea Butter", "Membantu melembapkan secara ekstra dan menjaga kulit atau bibir tetap lembut tidak kering."),
    (("jojoba", "simmondsia chinensis"), "Jojoba Oil", "Membantu menutrisi dan melembutkan kulit secara alami tanpa terasa lengket."),
    (("tocopherol", "vitamin e"), "Vitamin E (Tocopherol)", "Antioksidan yang membantu menutrisi kulit dan melindungi kelembapan alami kulit."),
    (("kaolin", "bentonite", "clay", "charcoal"), "Natural Clay / Kaolin", "Membantu menyerap kelebihan minyak dan membersihkan kotoran yang menyumbat pori-pori."),
    (("zinc oxide", "zinc pca", "zinc"), "Zinc", "Membantu mengontrol produksi minyak berlebih sekaligus merawat kulit berjerawat atau melindungi dari sinar UV."),
    (("titanium dioxide", "ethylhexyl methoxycinnamate", "bis-ethylhexyloxyphenol", "uv filter"), "UV Filter Complex", "Membantu melindungi kulit secara optimal dari paparan sinar UVA dan UVB."),
    (("biotin", "castor oil", "ginseng"), "Biotin / Botanical Extract", "Membantu menutrisi akar bulu mata dan alis agar tampak lebih kuat, tebal, dan terawat."),
    (("hydrocolloid",), "Hydrocolloid", "Membantu menyerap cairan jerawat sekaligus melindungi area jerawat dari kotoran dan gesekan."),
]

BENEFIT_SIGNAL_PHRASES: list[tuple[tuple[str, ...], str]] = [
    (("spf 50", "spf50", "pa++++", "pa+++", "sunscreen", "uv protection"), "memberikan perlindungan optimal terhadap sinar UVA dan UVB tanpa terasa berat"),
    (("oil control", "matte", "sebum", "pori", "pore"), "membantu mengontrol minyak berlebih dan menjaga tampilan bebas kilap"),
    (("acne", "jerawat", "blemish", "calming acne", "spot"), "membantu merawat kulit berjerawat serta menenangkan area kemerahan"),
    (("skin barrier", "barrier", "repair", "cica", "soothing", "sensitive"), "membantu menjaga kekuatan skin barrier dan menenangkan kulit sensitif"),
    (("bright", "glow", "cerah", "whitening", "dark spot", "noda"), "membantu mencerahkan kulit kusam dan menyamarkan noda gelap agar tampak bercahaya"),
    (("hydrat", "moist", "lembap", "melembap", "dry skin", "dehydrated"), "memberikan hidrasi mendalam agar kulit tetap lembap, lembut, dan kenyal"),
    (("coverage", "conceal", "blur", "flawless", "cushion", "foundation"), "memberikan daya tutup halus merata yang menyamarkan noda dan pori dengan hasil nyaman"),
    (("long wear", "longwear", "tahan lama", "waterproof", "transferproof", "12 jam", "24h"), "memiliki ketahanan pemakaian lama yang tetap rapi untuk aktivitas seharian"),
    (("exfoliat", "peeling", "low ph", "smooth", "dead skin"), "membantu membersihkan sel kulit mati dan kotoran dengan lembut tanpa membuat kulit terasa ketarik"),
    (("eyelash", "brow", "bulu mata", "alis"), "membantu menutrisi serta merawat kekuatan bulu mata dan alis agar tampak lebih lentik dan lebat"),
    (("deodorant", "roll on", "roll-on", "antiperspirant"), "membantu mengurangi keringat berlebih, menjaga kesegaran sepanjang hari, dan mencegah bau badan"),
    (("body mist", "parfum", "eau de", "cologne", "perfume"), "memberikan keharuman lembut yang menyegarkan sepanjang hari untuk aktivitas harian"),
    (("shampoo", "sampo", "conditioner", "hair", "rambut"), "membantu membersihkan, menutrisi, dan menjaga kelembutan serta kesehatan helai rambut"),
]

CATEGORY_USAGE_GUIDES: list[tuple[tuple[str, ...], str]] = [
    (
        ("roll on", "roll-on", "deodorant", "antiperspirant"),
        "1. Pastikan kulit area ketiak dalam keadaan bersih dan kering setelah mandi.\n"
        "2. Oleskan roll-on secukupnya secara merata pada area ketiak.\n"
        "3. Biarkan mengering beberapa saat sebelum mengenakan pakaian agar terasa nyaman dan tidak meninggalkan noda.",
    ),
    (
        ("body mist", "fragrance mist", "parfum", "eau de", "cologne", "perfume"),
        "1. Semprotkan pada titik nadi tubuh (pergelangan tangan, leher, atau di belakang telinga) dari jarak sekitar 15–20 cm.\n"
        "2. Dapat disemprotkan ulang sesuai kebutuhan agar kesegaran dan aromanya tetap terjaga sepanjang hari.",
    ),
    (
        ("shampoo", "sampo"),
        "1. Basahi rambut dan kulit kepala secara menyeluruh.\n"
        "2. Tuangkan shampoo secukupnya ke telapak tangan, busakan, lalu pijat lembut kulit kepala selama 1–2 menit.\n"
        "3. Bilas hingga bersih sempurna dan lanjutkan dengan conditioner bila diperlukan.",
    ),
    (
        ("conditioner", "hair mask"),
        "1. Setelah keramas, peras lembut kelebihan air pada rambut.\n"
        "2. Aplikasikan produk secukupnya dari batang hingga ujung rambut, hindari kulit kepala.\n"
        "3. Diamkan 2–5 menit lalu bilas hingga bersih.",
    ),
    (
        ("body scrub", "lulur"),
        "1. Aplikasikan merata pada kulit tubuh yang bersih dalam kondisi lembap atau sedikit basah.\n"
        "2. Pijat lembut dengan gerakan memutar untuk membantu mengangkat sel kulit mati.\n"
        "3. Bilas hingga bersih dengan air lalu keringkan dengan handuk lembut.",
    ),
    (
        ("cushion",),
        "1. Tekan puff secara perlahan pada bantalan cushion secukupnya.\n"
        "2. Tap-tap merata ke seluruh wajah dan leher dari bagian tengah ke arah luar.\n"
        "3. Tambahkan lapisan tipis pada area yang membutuhkan coverage ekstra.\n\n"
        "• Tips Tambahan: Aplikasikan setelah skincare dan sunscreen menyerap sempurna agar hasilnya lebih halus dan tahan lama.",
    ),
    (
        ("setting spray", "face mist"),
        "1. Kocok botol terlebih dahulu sebelum digunakan agar formulanya tercampur merata.\n"
        "2. Posisikan botol berjarak sekitar 20–30 cm dari wajah dengan mata tertutup.\n"
        "3. Semprotkan merata membentuk huruf \"X\" atau \"T\".\n"
        "4. Biarkan mengering alami tanpa diusap kasar.\n\n"
        "• Tips Tambahan: Dapat dipakai sebelum makeup sebagai skin prep maupun sesudah riasan agar makeup lebih menempel.",
    ),
    (
        ("sunscreen", "sunblock", "uv"),
        "1. Gunakan pada tahap akhir rutinitas skincare pagi sebelum mengaplikasikan makeup.\n"
        "2. Ambil produk sebanyak dua ruas jari untuk melindungi wajah dan leher.\n"
        "3. Oleskan secara merata 15 menit sebelum beraktivitas di luar ruangan.\n"
        "4. Ulangi pemakaian setiap 2–3 jam terutama bila berkeringat atau terpapar matahari.",
    ),
    (
        ("micellar",),
        "1. Tuangkan micellar water secukupnya ke kapas bersih.\n"
        "2. Usapkan lembut pada wajah, area mata, dan bibir untuk mengangkat makeup serta kotoran.\n"
        "3. Lanjutkan dengan facial wash untuk pembersihan ganda yang optimal.",
    ),
    (
        ("cleanser", "facial wash", "face wash", "sabun", "cleansing"),
        "1. Basahi wajah dengan air dan tuangkan produk secukupnya ke telapak tangan hingga berbusa lembut.\n"
        "2. Pijat perlahan ke seluruh wajah dengan gerakan memutar selama 30–60 detik.\n"
        "3. Bilas hingga bersih dengan air dan keringkan menggunakan handuk lembut.",
    ),
    (
        ("toner", "essence"),
        "1. Pastikan wajah telah dibersihkan dengan facial wash.\n"
        "2. Tuangkan produk secukupnya ke telapak tangan atau kapas.\n"
        "3. Tepuk-tepuk perlahan ke wajah dan leher hingga meresap sebelum lanjut ke serum.",
    ),
    (
        ("eyelash", "lash", "brow"),
        "1. Pastikan area bulu mata dan alis dalam keadaan bersih dan kering.\n"
        "2. Aplikasikan serum secara tipis menggunakan aplikator di sepanjang garis akar bulu mata dan helai alis.\n"
        "3. Gunakan secara rutin setiap malam sebelum tidur untuk hasil optimal.",
    ),
    (
        ("acne patch", "patch"),
        "1. Bersihkan dan keringkan area wajah yang berjerawat terlebih dahulu (jangan diberi krim sebelum menempel).\n"
        "2. Lepaskan patch secara hati-hati dan tempelkan tepat di atas jerawat.\n"
        "3. Tekan perlahan selama beberapa detik agar menempel sempurna, lalu ganti setelah 6–8 jam atau saat patch memutih.",
    ),
    (
        ("spot", "acne treatment", "acne cream"),
        "1. Bersihkan wajah dan selesaikan tahapan toner atau pelembap terlebih dahulu.\n"
        "2. Ambil produk secukupnya menggunakan ujung jari atau cotton bud bersih.\n"
        "3. Oleskan tipis hanya pada titik jerawat pada malam hari atau sesuai kebutuhan.",
    ),
    (
        ("peeling", "clay", "masker", "mask"),
        "1. Aplikasikan secara merata pada wajah yang telah dibersihkan dan dikeringkan, hindari area mata dan bibir.\n"
        "2. Diamkan selama 10–15 menit sesuai petunjuk pemakaian.\n"
        "3. Bilas wajah hingga bersih dengan air hangat/normal lalu lanjutkan dengan pelembap.",
    ),
    (
        ("serum", "ampoule"),
        "1. Gunakan setelah membersihkan wajah dan memakai toner.\n"
        "2. Teteskan 2–3 tetes serum ke telapak tangan atau langsung pada wajah.\n"
        "3. Ratakan lembut menggunakan ujung jari dan diamkan hingga meresap sebelum memakai pelembap.",
    ),
    (
        ("body serum", "body lotion", "body cream", "body wash", "lotion"),
        "1. Pastikan kulit tubuh dalam kondisi bersih (sebaiknya segera setelah mandi).\n"
        "2. Tuangkan produk secukupnya ke telapak tangan.\n"
        "3. Usapkan secara merata ke seluruh tubuh, terutama area yang terasa kering, pagi dan malam hari.",
    ),
    (
        ("moisturizer", "cream", "gel", "emulsion", "sleeping mask"),
        "1. Ambil produk secukupnya setelah tahap toner dan serum.\n"
        "2. Oleskan secara merata pada seluruh wajah dan leher.\n"
        "3. Pijat lembut hingga meresap sempurna pada pagi dan malam hari.",
    ),
    (
        ("lip", "tint", "lipstick", "gloss", "balm"),
        "1. Pastikan kondisi bibir bersih dan lembap.\n"
        "2. Aplikasikan mulai dari bagian tengah bibir lalu ratakan ke arah sudut bibir.\n"
        "3. Tambah lapisan bila ingin warna lebih intens atau lebih mengilap.",
    ),
    (
        ("powder", "bedak", "blush", "concealer", "foundation", "primer", "mascara", "eyebrow", "eyeliner"),
        "1. Pastikan kulit wajah sudah dipersiapkan dengan skincare dasar atau base makeup.\n"
        "2. Aplikasikan secukupnya menggunakan puff, spons, atau kuas bersih pada area yang diinginkan.\n"
        "3. Baurkan perlahan agar tampak halus dan menyatu alami pada kulit.",
    ),
]


class _PlainTextHTMLParser(HTMLParser):
    """Convert Shopify / e-commerce HTML descriptions into structured line breaks."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip_depth += 1
        elif t in ("br", "p", "div", "li", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")
            if t == "li":
                self.parts.append("• ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t in ("p", "div", "ul", "ol", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.parts.append(data)


def html_to_clean_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    parser = _PlainTextHTMLParser()
    parser.feed(raw_html)
    parser.close()
    text = html.unescape("".join(parser.parts))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def build_base_product_key(brand: str, nama: str) -> str:
    """Group shade/size variants of the same formula under a canonical key."""
    cleaned = clean_product_query(brand=brand, product_name=nama).query.lower()
    base = re.sub(r"\b\d+(?:\.\d+)?\s?(?:ml|gr|g|mg|oz)\b", " ", cleaned)
    base = re.sub(r"\b(?:full|refill|mini|travel size|isi ulang)\b", " ", base)
    base = re.sub(r"\b0?\d\b", " ", base)
    base = re.sub(r"[^a-z0-9]+", " ", base).strip()
    return f"{(brand or '').strip().lower()}|{base}"


def _get_openai_compatible_config() -> tuple[str, str, str]:
    api_key = (os.environ.get("AI_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    base_url = (
        os.environ.get("AI_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).strip()
    model = (os.environ.get("AI_MODEL") or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip()
    return api_key, base_url, model


def _resolve_chat_completions_url(base_url: str) -> str:
    clean = base_url.rstrip("/")
    if clean.endswith("/chat/completions"):
        return clean
    if clean.endswith("/v1"):
        return f"{clean}/chat/completions"
    return f"{clean}/v1/chat/completions"


def get_ai_provider_info() -> dict[str, Any]:
    ai_key, base_url, ai_model = _get_openai_compatible_config()
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if ai_key:
        provider = "9router/openai" if "openai.com" not in base_url else "openai"
        return {"provider": provider, "model": ai_model, "configured": True}
    if gemini_key:
        return {"provider": "gemini", "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"), "configured": True}
    return {"provider": "smart_id", "model": "web-extractor-id", "configured": False}


def _clean_lookup_terms(brand: str, nama: str) -> list[str]:
    base = re.sub(r"\[[^\]]+\]", " ", nama or "")
    # Remove standalone numeric store/catalog codes like "119 /" before product name
    base = re.sub(r"\b\d{2,4}\s*/\s*", " ", base)
    base = base.replace("/", " ")
    cleaned_q = clean_product_query(brand=brand, product_name=base).query
    # Short focused query (up to 5 words without trailing volume) for retailer GraphQL/search
    no_size = re.sub(r"\b\d+(?:\.\d+)?\s?(?:ml|gr|g|mg|oz)\b", "", cleaned_q, flags=re.I)
    short_q = " ".join(no_size.split()[:5]).strip()
    terms: list[str] = []
    for t in (short_q, cleaned_q):
        if t and t not in terms:
            terms.append(t)
    return terms


async def _lookup_shopify_text(
    client: httpx.AsyncClient,
    store_url: str,
    query: str,
    brand: str,
    nama: str,
    kategori: str = "",
) -> dict[str, Any] | None:
    products = await _fetch_shopify_catalog(client, store_url)
    if not products:
        return None
    best_score = 0.0
    best_prod: dict[str, Any] | None = None
    for prod in products:
        p_title = str(prod.get("title") or "")
        ok, sc = is_confident_product_match(brand, nama or query, p_title, kategori=kategori)
        if ok and sc > best_score:
            best_score = sc
            best_prod = prod
    if not best_prod:
        return None
    body_text = html_to_clean_text(str(best_prod.get("body_html") or ""))
    if not body_text:
        return None
    host = urlparse(store_url).netloc.replace("www.", "")
    return {"source": f"Shopify ({host})", "title": str(best_prod.get("title") or ""), "raw_text": body_text}


async def _lookup_guardian_text(
    client: httpx.AsyncClient,
    brand: str,
    nama: str,
    kategori: str = "",
) -> dict[str, Any] | None:
    items: list[dict[str, Any]] = []
    for term in _clean_lookup_terms(brand, nama):
        try:
            resp = await client.post(
                "https://guardianindonesia.co.id/graphql",
                json={"query": GUARDIAN_TEXT_QUERY, "variables": {"search": term, "pageSize": 8}},
                headers={"User-Agent": DEFAULT_USER_AGENT, "Content-Type": "application/json"},
                timeout=12.0,
            )
            if resp.status_code != 200:
                continue
            batch = (((resp.json() or {}).get("data") or {}).get("products") or {}).get("items") or []
            if batch:
                items.extend(batch)
                break
        except Exception:
            continue

    best_score = 0.0
    best_item: dict[str, Any] | None = None
    for it in items:
        p_name = str(it.get("name") or "")
        ok, sc = is_confident_product_match(brand, nama, p_name, kategori=kategori)
        if ok and sc > best_score:
            best_score = sc
            best_item = it
    if not best_item:
        return None

    short_txt = html_to_clean_text(((best_item.get("short_description") or {}).get("html")) or "")
    desc_txt = html_to_clean_text(((best_item.get("description") or {}).get("html")) or "")
    combined = "\n".join(part for part in (short_txt, desc_txt) if part).strip()
    if not combined:
        return None
    return {"source": "Guardian Indonesia", "title": str(best_item.get("name") or ""), "raw_text": combined}


async def _lookup_incidecoder_text(
    client: httpx.AsyncClient,
    brand: str,
    nama: str,
    kategori: str = "",
) -> dict[str, Any] | None:
    terms = _clean_lookup_terms(brand, nama)
    if not terms:
        return None
    try:
        resp = await client.get(
            f"https://incidecoder.com/search?query={quote_plus(terms[0])}",
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=10.0,
        )
        if resp.status_code != 200:
            return None
        matches = re.findall(r'<a[^>]*href="(/products/[^"]+)"[^>]*>(.*?)</a>', resp.text, flags=re.S | re.I)
        best_href = ""
        best_score = 0.0
        for href, raw_anchor in matches:
            anchor_title = html_to_clean_text(raw_anchor) or href.replace("/products/", "").replace("-", " ")
            ok, sc = is_confident_product_match(brand, nama, anchor_title, kategori=kategori)
            if ok and sc > best_score:
                best_score = sc
                best_href = href
        if not best_href:
            return None
        prod_resp = await client.get(
            f"https://incidecoder.com{best_href}",
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=10.0,
        )
        if prod_resp.status_code != 200:
            return None
        page_html = prod_resp.text
        h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, flags=re.S | re.I)
        page_title = html_to_clean_text(h1_m.group(1)) if h1_m else best_href
        ok, _ = is_confident_product_match(brand, nama, page_title, kategori=kategori)
        if not ok:
            return None

        key_ings = []
        for m in re.findall(r'<a[^>]*href="/ingredients/[^"]+"[^>]*>([^<]+)</a>', page_html, flags=re.I):
            ing = html.unescape(m).strip()
            if ing and ing not in key_ings:
                key_ings.append(ing)
        summary_m = re.search(r'id="product-details-content"[^>]*>(.*?)</div>', page_html, flags=re.S | re.I)
        summary_txt = html_to_clean_text(summary_m.group(1)) if summary_m else ""
        if not (key_ings or summary_txt):
            return None
        return {"source": "INCI Decoder", "summary": summary_txt[:1000], "ingredients": key_ings[:25]}
    except Exception:
        return None


async def lookup_product_knowledge(
    brand: str,
    nama: str,
    shopify_domain: str = "",
    kategori: str = "",
) -> dict[str, Any]:
    """Gather official descriptions & real ingredients from Shopify, Guardian, and INCI Decoder."""
    terms = _clean_lookup_terms(brand, nama)
    query = terms[0] if terms else clean_product_query(brand=brand, product_name=nama).query
    base_key = build_base_product_key(brand, nama)

    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
        store_url = _resolve_shopify_store_url(brand, query, override_domain=shopify_domain)
        shopify_task = (
            _lookup_shopify_text(client, store_url, query, brand, nama, kategori=kategori)
            if store_url
            else asyncio.sleep(0, result=None)
        )
        guardian_task = _lookup_guardian_text(client, brand, nama, kategori=kategori)
        inci_task = _lookup_incidecoder_text(client, brand, nama, kategori=kategori)

        shopify_hit, guardian_hit, inci_hit = await asyncio.gather(
            shopify_task,
            guardian_task,
            inci_task,
            return_exceptions=True,
        )

    evidence: dict[str, Any] = {
        "query": query,
        "base_key": base_key,
        "sources_used": [],
        "raw_texts": [],
        "inci_ingredients": [],
    }
    for hit in (shopify_hit, guardian_hit):
        if isinstance(hit, dict) and hit.get("raw_text"):
            evidence["sources_used"].append(hit["source"])
            evidence["raw_texts"].append(f"[{hit['source']} - {hit['title']}]\n{hit['raw_text'][:2200]}")

    if isinstance(inci_hit, dict):
        evidence["sources_used"].append("INCI Decoder")
        if inci_hit.get("summary"):
            evidence["raw_texts"].append(f"[INCI Decoder]\n{inci_hit['summary']}")
        if inci_hit.get("ingredients"):
            evidence["inci_ingredients"] = inci_hit["ingredients"]

    return evidence


def _looks_indonesian(text: str) -> bool:
    low = (text or "").lower()
    id_markers = ("yang", "untuk", "dengan", "kulit", "wajah", "membantu", "gunakan", "secukupnya", "menjaga", "merata")
    en_markers = ("the ", "with ", "skin ", "apply ", "gently", "formula", "helps ", "moisture", "for all skin")
    id_hits = sum(1 for m in id_markers if m in low)
    en_hits = sum(1 for m in en_markers if m in low)
    return id_hits >= max(2, en_hits + 1)


def _extract_section_lines(raw_text: str, heading_keywords: tuple[str, ...]) -> list[str]:
    if not raw_text:
        return []
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    captured: list[str] = []
    capturing = False
    stop_keywords = (
        "manfaat", "benefit", "kandungan", "ingredient", "hero ingredient",
        "cara pakai", "cara penggunaan", "how to use", "directions",
        "ukuran", "no. bpom", "bpom", "netto", "shade",
    )
    for ln in lines:
        low = ln.lower().rstrip(":")
        if any(kw in low for kw in heading_keywords) and len(low) <= 45:
            capturing = True
            if ":" in ln:
                after = ln.split(":", 1)[1].strip()
                if after:
                    captured.append(after)
            continue
        if capturing:
            if any(low.startswith(sk) for sk in stop_keywords) and len(low) <= 45:
                break
            captured.append(ln)
            if len(captured) >= 8:
                break
    return captured


def _infer_hero_ingredients_from_text(nama: str, kategori: str, evidence: dict[str, Any]) -> str:
    combined = f"{nama}\n" + "\n".join(evidence.get("raw_texts") or []) + "\n" + ", ".join(evidence.get("inci_ingredients") or [])
    low = combined.lower()
    bullets: list[str] = []
    seen_labels: set[str] = set()

    for aliases, label, role in KNOWN_INGREDIENT_ROLES:
        if any(re.search(rf"\b{re.escape(al)}\b", low) for al in aliases):
            if label not in seen_labels:
                seen_labels.add(label)
                bullets.append(f"• {label}: {role}")
                if len(bullets) >= 4:
                    break

    if len(bullets) < 2:
        raw_joined = "\n".join(evidence.get("raw_texts") or [])
        for line in _extract_section_lines(raw_joined, ("hero ingredient", "kandungan", "key ingredient")):
            cleaned = line.lstrip("•-* ").strip()
            if cleaned and len(cleaned) < 200 and _looks_indonesian(cleaned) and cleaned not in seen_labels:
                bullets.append(f"• {cleaned}")
                seen_labels.add(cleaned)
                if len(bullets) >= 4:
                    break

    if len(bullets) < 2 and evidence.get("inci_ingredients"):
        for ing in evidence["inci_ingredients"]:
            if len(bullets) >= 3:
                break
            if ing not in seen_labels and not any(ing.lower() in s.lower() for s in seen_labels):
                seen_labels.add(ing)
                bullets.append(f"• {ing}: Bahan pendukung formula untuk membantu kenyamanan dan menjaga kondisi kulit saat pemakaian.")

    if not bullets:
        cat_low = f"{nama} {kategori}".lower()
        if any(k in cat_low for k in ("roll on", "roll-on", "deodorant", "antiperspirant")):
            return (
                "• Odor-Control & Antiperspirant Agents: Membantu mengurangi keringat berlebih sekaligus mencegah bau badan sepanjang hari.\n"
                "• Skin Conditioning Agents: Membantu menjaga kulit area ketiak tetap terasa lembut dan nyaman."
            )
        if any(k in cat_low for k in ("body mist", "parfum", "eau de", "cologne", "perfume")):
            return (
                "• Fragrance Blend: Memberikan aroma menyegarkan yang tahan lama untuk aktivitas sehari-hari.\n"
                "• Moisturizing Humectant: Membantu menjaga kulit terasa nyaman saat disemprotkan."
            )
        if any(k in cat_low for k in ("shampoo", "sampo", "conditioner", "hair")):
            return (
                "• Mild Cleansing / Conditioning Agents: Membantu membersihkan dan menjaga kelembutan helai rambut.\n"
                "• Panthenol & Botanical Extracts: Membantu menutrisi agar rambut tampak sehat dan mudah diatur."
            )
        if "makeup" in cat_low or "cushion" in cat_low or "lip" in cat_low:
            return (
                "• Skin Conditioning Agents: Membantu menjaga kulit atau bibir tetap terasa lembut dan nyaman selama riasan dipakai.\n"
                "• Light Mineral Pigments: Memberikan warna yang menyatu alami dengan hasil halus merata."
            )
        return (
            "• Bahan Aktif Perawatan Kulit Pilihan: Membantu menutrisi, menjaga kelembapan, dan mendukung kesehatan skin barrier.\n"
            "• Humektan Pelembap: Membantu menjaga kadar air kulit agar tetap terasa halus dan nyaman."
        )
    return "\n".join(bullets)


def _infer_usage(nama: str, kategori: str, evidence: dict[str, Any]) -> str:
    raw_joined = "\n".join(evidence.get("raw_texts") or [])
    usage_lines = _extract_section_lines(raw_joined, ("cara pakai", "cara penggunaan"))
    if len(usage_lines) >= 2 and _looks_indonesian(" ".join(usage_lines)):
        formatted = []
        for idx, line in enumerate(usage_lines[:5], start=1):
            clean_ln = re.sub(r"^(?:\d+[.)]|[•\-*])\s*", "", line).strip()
            if clean_ln:
                formatted.append(f"{idx}. {clean_ln}")
        if formatted:
            return "\n".join(formatted)

    combined = f"{nama} {kategori}".lower()
    for keywords, template in CATEGORY_USAGE_GUIDES:
        if any(kw in combined for kw in keywords):
            return template
    return (
        "1. Pastikan area kulit dalam kondisi bersih sebelum pemakaian.\n"
        "2. Ambil produk secukupnya dan aplikasikan secara merata.\n"
        "3. Gunakan secara rutin sesuai kebutuhan untuk hasil optimal."
    )


def _infer_product_type_label(nama: str, kategori: str) -> str:
    combined = f"{nama} {kategori}".lower()
    mapping = (
        ("roll on", "deodorant roll-on"),
        ("roll-on", "deodorant roll-on"),
        ("deodorant", "deodorant perawatan ketiak"),
        ("antiperspirant", "deodorant antiperspirant"),
        ("body mist", "body mist penyegar tubuh"),
        ("parfum", "parfum pewangi tubuh"),
        ("eau de", "parfum pewangi tubuh"),
        ("shampoo", "shampoo perawatan rambut"),
        ("sampo", "shampoo perawatan rambut"),
        ("conditioner", "conditioner pelembut rambut"),
        ("body scrub", "lulur / body scrub eksfoliasi tubuh"),
        ("cushion", "cushion wajah"),
        ("setting spray", "penyemprot pengunci riasan (setting spray)"),
        ("sunscreen", "tabir surya (sunscreen)"),
        ("micellar", "pembersih wajah micellar water"),
        ("cleanser", "sabun pembersih wajah"),
        ("facial wash", "sabun pembersih wajah"),
        ("toner", "toner wajah"),
        ("acne patch", "stiker perawatan jerawat (acne patch)"),
        ("spot", "krim perawatan titik jerawat"),
        ("eyelash", "serum perawatan bulu mata dan alis"),
        ("serum", "serum perawatan kulit"),
        ("moisturizer", "pelembap wajah (moisturizer)"),
        ("barrier cream", "krim pelembap skin barrier"),
        ("cream", "krim perawatan kulit"),
        ("gel", "pelembap bertekstur gel ringan"),
        ("lip tint", "pewarna bibir bertekstur ringan (lip tint)"),
        ("lip cream", "pewarna bibir bertekstur lembut (lip cream)"),
        ("powder", "bedak wajah"),
        ("body serum", "serum perawatan kulit tubuh"),
    )
    for kw, label in mapping:
        if kw in combined:
            return label
    leaf = (kategori or "").split("/")[-1].strip()
    return leaf.lower() if leaf else "produk perawatan kecantikan"


def _infer_description(brand: str, nama: str, kategori: str, evidence: dict[str, Any]) -> str:
    raw_joined = "\n".join(evidence.get("raw_texts") or [])
    id_sentences: list[str] = []
    for ln in raw_joined.splitlines():
        s = ln.strip()
        low = s.lower()
        if not s or s.startswith(("•", "-", "*", "[")) or len(s) < 35:
            continue
        if any(skip in low for skip in ("bpom", "na1", "netto", "hero ingredient", "cara pakai", "how to use", "ingredients")):
            continue
        if _looks_indonesian(s):
            id_sentences.append(s)
            if len(id_sentences) >= 2:
                break

    if id_sentences:
        joined = " ".join(id_sentences)
        return joined[:357].rsplit(" ", 1)[0] + "..." if len(joined) > 360 else joined

    clean_name = re.sub(r"\[[^\]]+\]", "", nama or "").strip()
    clean_name = re.sub(r"\bG2G\b", "Glad2Glow", clean_name, flags=re.I)
    # Remove redundant "BRAND 119 / BRAND ..." store prefixes
    if brand:
        clean_name = re.sub(rf"^{re.escape(brand)}\s+\d{{2,4}}\s*/\s*{re.escape(brand)}\s+", f"{brand} ", clean_name, flags=re.I)
    clean_name = re.sub(r"\s*[-–|]\s*(?:FULL|REFILL)?\s*\d{1,2}\.?\s*[A-Za-z ]+$", "", clean_name, flags=re.I).strip()
    brand_prefix = f"{brand} " if brand and brand.lower() not in clean_name.lower() else ""
    product_type = _infer_product_type_label(nama, kategori)

    signal_pool = f"{nama} {kategori} {raw_joined}".lower()
    matched_benefits: list[str] = []
    for kws, phrase in BENEFIT_SIGNAL_PHRASES:
        if any(kw in signal_pool for kw in kws):
            matched_benefits.append(phrase)
            if len(matched_benefits) >= 2:
                break

    if matched_benefits:
        benefits_txt = " serta ".join(matched_benefits)
        return (
            f"{brand_prefix}{clean_name} merupakan {product_type} yang diformulasikan untuk "
            f"{benefits_txt}, sehingga nyaman digunakan dalam rutinitas harian."
        )
    return (
        f"{brand_prefix}{clean_name} merupakan {product_type} yang diformulasikan untuk memberikan hasil nyaman, "
        "praktis digunakan sehari-hari, serta membantu merawat tampilan kulit tetap sehat dan terawat."
    )


def _build_llm_prompt(brand: str, nama: str, kategori: str, evidence: dict[str, Any]) -> str:
    raw_context = "\n\n".join(evidence.get("raw_texts") or [])[:3200]
    inci_list = ", ".join((evidence.get("inci_ingredients") or [])[:25])
    return (
        "Kamu adalah penulis katalog e-commerce kecantikan berbahasa Indonesia untuk beautykendari.id.\n"
        "Buat isian kolom Excel produk secara akurat, ringkas, profesional, tidak lebay, dan berdasarkan data sumber berikut.\n"
        "Balas HANYA dalam JSON valid dengan tepat 3 key: \"deskripsi\", \"kandungan\", \"cara_pakai\".\n\n"
        "ATURAN FORMAT WAJIB:\n"
        "1. \"deskripsi\": 1-2 kalimat ringkas berbahasa Indonesia yang jelas menjelaskan jenis produk, fungsi utama, dan keunggulan singkat.\n"
        "2. \"kandungan\": 2-4 poin kandungan utama (hero ingredients) format bullet `• Nama Bahan: Penjelasan singkat fungsinya.` dipisahkan newline \\n.\n"
        "3. \"cara_pakai\": 3-4 langkah bernomor `1. ...`, `2. ...`, `3. ...` (boleh tambah baris kosong lalu `• Tips Tambahan: ...` jika relevan) dipisahkan newline \\n.\n"
        "Jangan mengarang kandungan bahan kimia jika tidak disebut di nama produk atau data sumber.\n\n"
        f"Nama Produk: {nama}\n"
        f"Brand: {brand}\n"
        f"Kategori: {kategori}\n"
        f"Daftar INCI dari Web: {inci_list or '-'}\n"
        f"Teks Referensi Sumber Resmi:\n{raw_context or '(Susun aman sesuai jenis/kategori & bahan yang tertulis di nama produk)'}\n"
    )


def _parse_json_object(text: str) -> dict[str, str] | None:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.S).strip()
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, flags=re.S)
        if not m:
            return None
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    if not isinstance(obj, dict):
        return None
    desc = str(obj.get("deskripsi") or "").strip()
    kand = str(obj.get("kandungan") or "").strip()
    cara = str(obj.get("cara_pakai") or "").strip()
    if desc and kand and cara:
        return {"deskripsi": desc, "kandungan": kand, "cara_pakai": cara}
    return None


async def _call_openai_compatible(prompt: str) -> dict[str, str] | None:
    api_key, base_url, model = _get_openai_compatible_config()
    if not api_key:
        return None
    if not base_url.startswith(("http://", "https://")):
        base_url = f"https://{base_url}"
    endpoint = _resolve_chat_completions_url(base_url)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    payload_json_mode: dict[str, Any] = {
        "model": model,
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": prompt}],
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload_json_mode)
            if resp.status_code in (400, 422):
                resp = await client.post(
                    endpoint,
                    headers=headers,
                    json={"model": model, "temperature": 0.3, "messages": [{"role": "user", "content": prompt}]},
                )
        if resp.status_code != 200:
            return None
        data = resp.json()
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        return _parse_json_object(text)
    except Exception:
        return None


async def _call_gemini(prompt: str) -> dict[str, str] | None:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return None
    model = (os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, params={"key": api_key}, json=payload)
        if resp.status_code != 200:
            return None
        data = resp.json()
        text = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text") or ""
        return _parse_json_object(text)
    except Exception:
        return None


async def generate_product_copy(
    brand: str,
    nama: str,
    kategori: str,
    evidence: dict[str, Any],
    use_ai: bool = True,
) -> dict[str, Any]:
    """Generate clean Indonesian deskripsi, kandungan, and cara_pakai (9Router/OpenAI/Gemini or zero-key ID)."""
    ai_used = False
    generated: dict[str, str] | None = None

    if use_ai:
        prompt = _build_llm_prompt(brand, nama, kategori, evidence)
        ai_key, _, _ = _get_openai_compatible_config()
        if ai_key:
            generated = await _call_openai_compatible(prompt)
            ai_used = generated is not None
        elif (os.environ.get("GEMINI_API_KEY") or "").strip():
            generated = await _call_gemini(prompt)
            ai_used = generated is not None

    if not generated:
        generated = {
            "deskripsi": _infer_description(brand, nama, kategori, evidence),
            "kandungan": _infer_hero_ingredients_from_text(nama, kategori, evidence),
            "cara_pakai": _infer_usage(nama, kategori, evidence),
        }

    return {
        "deskripsi": generated["deskripsi"],
        "kandungan": generated["kandungan"],
        "cara_pakai": generated["cara_pakai"],
        "ai_used": ai_used,
        "sources_used": evidence.get("sources_used") or [],
    }
