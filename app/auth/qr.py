"""Self-contained ISO/IEC 18004 QR Code (Versions 1-10, Byte mode, ECC Level M) SVG encoder.

Generates scannable QR codes locally as `data:image/svg+xml;base64,...` URIs so TOTP secrets
never leave the server and strict CSP (`img-src 'self' data:`) requires no external CDNs.
"""

from __future__ import annotations

import base64

# ISO/IEC 18004 Table 9 — Level M specifications for Versions 1..10:
# (version, total_data_bytes, ec_per_block, groups[(num_blocks, data_cw_per_block)], align_centers)
_VERSION_SPECS: tuple[tuple[int, int, int, tuple[tuple[int, int], ...], tuple[int, ...]], ...] = (
    (1, 16, 10, ((1, 16),), ()),
    (2, 28, 16, ((1, 28),), (6, 18)),
    (3, 44, 26, ((1, 44),), (6, 22)),
    (4, 64, 18, ((2, 32),), (6, 26)),
    (5, 86, 24, ((2, 43),), (6, 30)),
    (6, 108, 16, ((4, 27),), (6, 34)),
    (7, 124, 18, ((4, 31),), (6, 22, 38)),
    (8, 154, 22, ((2, 38), (2, 39)), (6, 24, 42)),
    (9, 182, 22, ((3, 36), (2, 37)), (6, 26, 46)),
    (10, 216, 26, ((4, 43), (1, 44)), (6, 28, 50)),
)

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = [0] * ec_len
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        if factor != 0:
            for i in range(ec_len):
                rem[i] ^= _gf_mul(gen[i + 1], factor)
    return rem


def _select_spec(byte_len: int):
    for spec in _VERSION_SPECS:
        version, total_data_bytes = spec[0], spec[1]
        count_bits = 8 if version <= 9 else 16
        # 4-bit mode indicator + count_bits + payload bits
        if 4 + count_bits + byte_len * 8 <= total_data_bytes * 8:
            return spec
    raise ValueError("QR payload exceeds supported Version 10 Level M capacity")


def _encode_data_codewords(payload: bytes, version: int, total_data_bytes: int) -> list[int]:
    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload), 8 if version <= 9 else 16)
    for b in payload:
        push(b, 8)

    cap_bits = total_data_bytes * 8
    term_len = min(4, cap_bits - len(bits))
    bits.extend([0] * term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords = [
        sum(bits[i + k] << (7 - k) for k in range(8))
        for i in range(0, len(bits), 8)
    ]
    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(codewords) < total_data_bytes:
        codewords.append(pad_bytes[idx & 1])
        idx += 1
    return codewords


def _interleave_blocks(
    codewords: list[int],
    ec_per_block: int,
    groups: tuple[tuple[int, int], ...],
) -> list[int]:
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for count, block_len in groups:
        for _ in range(count):
            block = codewords[offset : offset + block_len]
            offset += block_len
            data_blocks.append(block)
            ec_blocks.append(_rs_remainder(block, ec_per_block))

    out: list[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for block in data_blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ec_per_block):
        for ec in ec_blocks:
            out.append(ec[i])
    return out


def _format_bits(mask: int) -> int:
    # ECC Level M = 00
    data = (0b00 << 3) | mask
    rem = data << 10
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= 0x537 << (shift - 10)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version: int) -> int:
    rem = version << 12
    for shift in range(17, 11, -1):
        if rem & (1 << shift):
            rem ^= 0x1F25 << (shift - 12)
    return (version << 12) | rem


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty(grid: list[list[int]]) -> int:
    n = len(grid)
    score = 0
    # Rule 1: adjacent modules in row/col
    for line in grid:
        run = 1
        for i in range(1, n):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    # Rule 2: 2x2 same-color blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # Rule 4: dark/light balance
    dark = sum(sum(row) for row in grid)
    total = n * n
    k = abs(dark * 20 - total * 10) // total
    score += k * 10
    return score


def _place_format(grid: list[list[int]], mask: int) -> None:
    n = len(grid)
    bits = _format_bits(mask)
    for i in range(6):
        grid[8][i] = (bits >> (14 - i)) & 1
    grid[8][7] = (bits >> 8) & 1
    grid[8][8] = (bits >> 7) & 1
    grid[7][8] = (bits >> 6) & 1
    for i in range(6):
        grid[5 - i][8] = (bits >> (5 - i)) & 1

    for i in range(7):
        grid[n - 1 - i][8] = (bits >> (14 - i)) & 1
    for i in range(8):
        grid[8][n - 8 + i] = (bits >> (7 - i)) & 1


def encode_qr_matrix(text: str) -> list[list[int]]:
    """Return a square 0/1 matrix representing the ISO/IEC 18004 QR code (Level M)."""
    payload = text.encode("utf-8")
    version, total_data_bytes, ec_per_block, groups, align_centers = _select_spec(len(payload))
    size = version * 4 + 17

    codewords = _encode_data_codewords(payload, version, total_data_bytes)
    stream = _interleave_blocks(codewords, ec_per_block, groups)

    grid = [[0] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            func[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, 1 if (in_outer and (on_border or in_center)) else 0)

    # Alignment patterns
    for ar in align_centers:
        for ac in align_centers:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (max(abs(dr), abs(dc)) != 1) else 0
                    set_func(ar + dr, ac + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        if not func[6][i]:
            set_func(6, i, 1 - (i % 2))
        if not func[i][6]:
            set_func(i, 6, 1 - (i % 2))

    # Reserve format areas + dark module
    for i in range(9):
        if not func[8][i]:
            set_func(8, i, 0)
        if not func[i][8]:
            set_func(i, 8, 0)
    for i in range(8):
        set_func(8, size - 1 - i, 0)
        set_func(size - 1 - i, 8, 0)
    set_func(size - 8, 8, 1)

    # Version info for Versions 7..10
    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            bit = (vbits >> i) & 1
            r = i // 3
            c = size - 11 + (i % 3)
            set_func(r, c, bit)
            set_func(c, r, bit)

    # Place interleaved data + EC bits in standard upward/downward 2-column zigzag
    bit_idx = 0
    total_bits = len(stream) * 8
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    if bit_idx < total_bits:
                        grid[r][c] = (stream[bit_idx >> 3] >> (7 - (bit_idx & 7))) & 1
                        bit_idx += 1
                    else:
                        grid[r][c] = 0
        upward = not upward
        col -= 2

    # Choose lowest-penalty mask (0..7)
    best_grid: list[list[int]] | None = None
    best_score = 10**9
    for mask in range(8):
        cand = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and _mask_condition(mask, r, c):
                    cand[r][c] ^= 1
        _place_format(cand, mask)
        score = _penalty(cand)
        if score < best_score:
            best_score = score
            best_grid = cand
    assert best_grid is not None
    return best_grid


def qr_svg(text: str, *, border: int = 4) -> str:
    """Render a compact SVG string for the given payload."""
    matrix = encode_qr_matrix(text)
    size = len(matrix)
    view_size = size + border * 2
    rects = []
    for r, row in enumerate(matrix):
        y = r + border
        for c, val in enumerate(row):
            if val:
                rects.append(f"M{c + border} {y}h1v1h-1z")
    path_data = "".join(rects)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view_size} {view_size}" '
        f'shape-rendering="crispEdges" role="img" aria-label="2FA QR Code">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<path d="{path_data}" fill="#0f172a"/>'
        f"</svg>"
    )


def qr_svg_data_url(text: str, *, border: int = 4) -> str:
    """Return a CSP-safe `data:image/svg+xml;base64,...` data URL for `<img src>`."""
    encoded = base64.b64encode(qr_svg(text, border=border).encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"
