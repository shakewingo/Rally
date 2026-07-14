"""Chinese translation of dynamic AI prose via Qwen-MT.

The static UI-chrome dictionary (frontend ui-zh.ts / types.ts) is hand-curated and
untouched. This layer handles the free-form AI text — briefings, pattern statements,
observations, concept labels — where a term-intervention glossary forces tennis
vocabulary to the equivalents a Chinese coach actually uses.

The chunk/parallel/fallback logic keeps the endpoint thin: batch texts into ~4000-char
chunks joined by a rare separator, translate each chunk in parallel, and fall back to
per-text calls if a chunk's translation doesn't round-trip the separator.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed

from . import qwen

# Rare separator used to batch many texts into one translation call and split back.
SEP = "\n\n---\n\n"
CHUNK_CHAR_LIMIT = 4000  # target chunk size before starting a new batch
MAX_WORKERS = 3          # concurrent chunks — modest, to stay under rate limits

# Term-intervention glossary: tennis vocabulary Qwen-MT can't know on its own.
# Flat static mapping in the spirit of DIM_LABEL_ZH; extend as new terms appear.
TENNIS_GLOSSARY: list[dict[str, str]] = [
    {"source": "forehand", "target": "正手"},
    {"source": "backhand", "target": "反手"},
    {"source": "serve", "target": "发球"},
    {"source": "volley", "target": "截击"},
    {"source": "slice", "target": "切削"},
    {"source": "topspin", "target": "上旋"},
    {"source": "backspin", "target": "下旋"},
    {"source": "groundstroke", "target": "底线抽击"},
    {"source": "approach shot", "target": "上网球"},
    {"source": "overhead", "target": "高压球"},
    {"source": "smash", "target": "扣杀"},
    {"source": "drop shot", "target": "放小球"},
    {"source": "lob", "target": "挑高球"},
    {"source": "passing shot", "target": "穿越球"},
    {"source": "return of serve", "target": "接发球"},
    {"source": "rally", "target": "多拍相持"},
    {"source": "baseline", "target": "底线"},
    {"source": "net", "target": "网前"},
    # Stances & footwork
    {"source": "open stance", "target": "开放式站位"},
    {"source": "closed stance", "target": "关闭式站位"},
    {"source": "neutral stance", "target": "中性站位"},
    {"source": "footwork", "target": "步法"},
    {"source": "split step", "target": "分腿垫步"},
    {"source": "recovery step", "target": "回位步法"},
    # Swing mechanics
    {"source": "backswing", "target": "引拍"},
    {"source": "takeback", "target": "引拍"},
    {"source": "follow-through", "target": "随挥"},
    {"source": "contact point", "target": "击球点"},
    {"source": "racket head", "target": "拍头"},
    {"source": "racket face", "target": "拍面"},
    {"source": "swing path", "target": "挥拍路径"},
    {"source": "grip", "target": "握拍"},
    {"source": "wrist snap", "target": "手腕发力"},
    {"source": "pronation", "target": "前臂内旋"},
    {"source": "extension", "target": "手臂伸展"},
    # Body & kinetic chain
    {"source": "weight transfer", "target": "重心转移"},
    {"source": "hip rotation", "target": "转髋"},
    {"source": "shoulder turn", "target": "转肩"},
    {"source": "kinetic chain", "target": "动力链"},
    {"source": "trunk stability", "target": "躯干稳定性"},
    {"source": "core", "target": "核心力量"},
    {"source": "loading", "target": "蓄力"},
    {"source": "balance", "target": "平衡"},
    # Coaching / timing concepts
    {"source": "timing", "target": "击球时机"},
    {"source": "tempo", "target": "挥拍节奏"},
    {"source": "consistency", "target": "稳定性"},
    {"source": "depth", "target": "击球深度"},
    {"source": "placement", "target": "落点"},
    {"source": "spin", "target": "旋转"},
    {"source": "pace", "target": "球速"},
    {"source": "unforced error", "target": "非受迫性失误"},
    {"source": "winner", "target": "制胜分"},
    {"source": "court positioning", "target": "场上站位"},
    {"source": "shot selection", "target": "选球"},
    {"source": "anticipation", "target": "预判"},
    # Framework / dimension names used across the app
    {"source": "competition", "target": "比赛"},
    {"source": "mechanics", "target": "技术动作"},
    {"source": "consistency under pressure", "target": "压力下的稳定性"},
]


def _call(text: str) -> str:
    """Translate one text through Qwen-MT with the tennis glossary."""
    return qwen.mt_translate(text, terms=TENNIS_GLOSSARY)


def translate_texts(texts: list[str]) -> list[str]:
    """Translate a batch of English texts to Chinese, preserving order.

    Batches texts into ~4000-char chunks joined by SEP and translates each chunk in
    parallel. If a chunk's translation doesn't split back into the same number of
    parts, that chunk falls back to per-text translation. A text whose translation
    fails is returned unchanged (the frontend leaves it uncached and retries).

    Args:
        texts (list[str]): English source strings.

    Returns:
        list[str]: Chinese translations aligned to the input order.
    """
    if not texts:
        return []

    # Group texts into chunks under the char limit, tracking original indices.
    chunks: list[tuple[list[str], list[int]]] = []
    current_chunk: list[str] = []
    current_indices: list[int] = []
    current_len = 0
    for i, text in enumerate(texts):
        if current_len + len(text) > CHUNK_CHAR_LIMIT and current_chunk:
            chunks.append((current_chunk, current_indices))
            current_chunk, current_indices, current_len = [], [], 0
        current_chunk.append(text)
        current_indices.append(i)
        current_len += len(text)
    if current_chunk:
        chunks.append((current_chunk, current_indices))

    results: dict[int, str] = {}

    def _do_chunk(chunk: list[str], indices: list[int]) -> None:
        translated = _call(SEP.join(chunk))
        parts = [p.strip() for p in translated.split(SEP)]
        if len(parts) == len(chunk):
            for i, part in zip(indices, parts):
                results[i] = part
        else:
            for i, text in zip(indices, chunk):
                results[i] = _call(text)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(_do_chunk, c, idx) for c, idx in chunks]
        for future in as_completed(futures):
            future.result()  # failures already handled inside _call

    return [results.get(i, text) for i, text in enumerate(texts)]
