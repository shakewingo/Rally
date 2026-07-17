"""One-off generator for the Rally PWA app icons (pure stdlib, no image deps)."""
import struct
import zlib
from pathlib import Path

BG = (0x3F, 0x8A, 0x5E)  # --green
FG = (0xF4, 0xEF, 0xE6)  # --paper

# Classic 5x7 dot-matrix "R"
GLYPH = [
    "11110",
    "10001",
    "10001",
    "11110",
    "10100",
    "10010",
    "10001",
]
GLYPH_COLS, GLYPH_ROWS = 5, 7

OUT_DIR = Path(__file__).resolve().parent.parent / "public"
SIZES = {"icon-192.png": 192, "icon-512.png": 512, "apple-touch-icon.png": 180}


def render(size: int) -> bytes:
    block = max(1, int(size * 0.6 / GLYPH_ROWS))
    gw, gh = block * GLYPH_COLS, block * GLYPH_ROWS
    ox, oy = (size - gw) // 2, (size - gh) // 2

    rows = bytearray()
    for y in range(size):
        rows.append(0)  # filter type: none
        gy = y - oy
        row_bits = GLYPH[gy // block] if 0 <= gy < gh else None
        for x in range(size):
            gx = x - ox
            lit = row_bits is not None and 0 <= gx < gw and row_bits[gx // block] == "1"
            rows.extend(FG if lit else BG)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 9)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    for name, size in SIZES.items():
        (OUT_DIR / name).write_bytes(render(size))
        print(f"wrote {OUT_DIR / name}")


if __name__ == "__main__":
    main()
