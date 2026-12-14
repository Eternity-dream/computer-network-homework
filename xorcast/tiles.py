"""按空间坐标分块和拼图。摘要始终取整图的 RGB 扫描行。"""

from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

SIDE = 128
TILE = 16
GRID = SIDE // TILE
COUNT = GRID**2
SIZE = TILE * TILE * 3
PRESETS = {
    name: Path(__file__).with_name("images") / f"{name}.png"
    for name in ("alpine", "spectrum")
}


def source(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (SIDE, SIDE))


def digest(image: Image.Image) -> str:
    return sha256(image.tobytes()).hexdigest()


def origin(index: int):
    row, col = divmod(index, GRID)
    return col * TILE, row * TILE


def split(image: Image.Image) -> list[bytes]:
    result = []
    for i in range(COUNT):
        x, y = origin(i)
        result.append(image.crop((x, y, x + TILE, y + TILE)).tobytes())
    return result


def assemble(blocks: dict[int, bytes]) -> Image.Image:
    picture = Image.new("RGB", (SIDE, SIDE), "#d9e8e3")
    draw = ImageDraw.Draw(picture)
    for i in range(COUNT):
        x, y = origin(i)
        if i in blocks:
            picture.paste(Image.frombytes("RGB", (TILE, TILE), blocks[i]), (x, y))
        else:
            draw.rectangle((x, y, x + 15, y + 15), outline="#f4f8f6")
            draw.line((x + 5, y + 5, x + 10, y + 10), fill="#2d5b63")
            draw.line((x + 5, y + 10, x + 10, y + 5), fill="#2d5b63")
    return picture
