import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter


def _rounded_mask(size: int, box: tuple[int, int, int, int], radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    return mask


def _vertical_gradient(
    size: int, c1: tuple[int, int, int], c2: tuple[int, int, int]
) -> Image.Image:
    img = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / (size - 1)
        r = int(c1[0] + (c2[0] - c1[0]) * t)
        g = int(c1[1] + (c2[1] - c1[1]) * t)
        b = int(c1[2] + (c2[2] - c1[2]) * t)
        draw.line([(0, y), (size - 1, y)], fill=(r, g, b, 255))
    return img


def make_tabuloci_icon(size: int = 1024) -> Image.Image:
    box = (48, 48, 976, 976)
    bg_mask = _rounded_mask(size, box, 200)
    metal = _vertical_gradient(size, (58, 62, 68), (24, 26, 30))

    rng = random.Random(42)
    sheen = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(sheen)
    for y in range(0, size, 2):
        val = rng.randint(120, 230)
        alpha = rng.randint(4, 13)
        s_draw.line([(0, y), (size - 1, y)], fill=(val, val, val, alpha), width=1)
    metal = Image.alpha_composite(metal, sheen)

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(metal, (0, 0), bg_mask)

    rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle(
        (52, 52, 972, 972), radius=196, outline=(120, 128, 138, 90), width=6
    )
    canvas = Image.alpha_composite(canvas, rim)

    t_mask = Image.new("L", (size, size), 0)
    m_draw = ImageDraw.Draw(t_mask)
    m_draw.rounded_rectangle((264, 256, 740, 354), radius=16, fill=255)
    m_draw.polygon(
        [(450, 350), (554, 350), (554, 772), (502, 704), (450, 772)], fill=255
    )
    m_draw.ellipse((628, 672, 724, 768), fill=255)

    shadow_mask = Image.new("L", (size, size), 0)
    shadow_mask.paste(t_mask, (0, 14))
    shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(14))
    shadow_layer = Image.new("RGBA", (size, size), (0, 0, 0, 130))
    shadow_canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_canvas.paste(shadow_layer, (0, 0), shadow_mask)
    canvas = Image.alpha_composite(canvas, shadow_canvas)

    silver = _vertical_gradient(size, (244, 246, 250), (142, 150, 160))
    silver_canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    silver_canvas.paste(silver, (0, 0), t_mask)
    return Image.alpha_composite(canvas, silver_canvas)


def main() -> None:
    assets_dir = Path("assets")
    assets_dir.mkdir(parents=True, exist_ok=True)
    img = make_tabuloci_icon()
    img.resize((512, 512), Image.Resampling.LANCZOS).save(
        assets_dir / "icon_preview.png", format="PNG"
    )
    img.resize((256, 256), Image.Resampling.LANCZOS).save(
        assets_dir / "icon.ico",
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("Saved assets/icon.ico and assets/icon_preview.png")


if __name__ == "__main__":
    main()