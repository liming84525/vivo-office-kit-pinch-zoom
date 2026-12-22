"""生成 PinchZoom 的应用图标（.ico）。

图案含义：深色圆角方块 + 两颗代表手指的圆点 + 向外/向内的双向箭头（放大/缩小）。
只用于打包时的 --icon 参数，图标文件本身不进仓库（build 产物）。
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw

SIZES = [16, 24, 32, 48, 64, 128, 256]
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", "PinchZoom.ico")

BG = (24, 30, 46, 255)
BG_EDGE = (56, 132, 244, 255)
FINGER = (240, 244, 252, 255)
ARROW = (94, 214, 168, 255)


def rounded(draw: ImageDraw.ImageDraw, box, radius, fill) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def draw_icon(size: int) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    m = max(1, s // 16)
    rounded(d, (m, m, s - m - 1, s - m - 1), radius=max(2, s // 5), fill=BG)
    d.rounded_rectangle((m, m, s - m - 1, s - m - 1), radius=max(2, s // 5),
                        outline=BG_EDGE, width=max(1, s // 48))

    # 两颗手指（一上一下）
    r = max(1.5, s * 0.11)
    cx = s * 0.5
    d.ellipse((cx - r, s * 0.27 - r, cx + r, s * 0.27 + r), fill=FINGER)
    d.ellipse((cx - r, s * 0.55 - r, cx + r, s * 0.55 + r), fill=FINGER)

    # 向外的箭头（上）与向内的箭头（下）
    aw = max(1, s // 22)
    d.line((cx - s * 0.16, s * 0.21, cx + s * 0.16, s * 0.21), fill=ARROW, width=aw)
    d.polygon([(cx - s * 0.05, s * 0.155), (cx + s * 0.05, s * 0.155), (cx, s * 0.085)], fill=ARROW)

    d.line((cx - s * 0.16, s * 0.62, cx + s * 0.16, s * 0.62), fill=ARROW, width=aw)
    d.polygon([(cx - s * 0.05, s * 0.675), (cx + s * 0.05, s * 0.675), (cx, s * 0.745)], fill=ARROW)

    return img


def main() -> int:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    images = [draw_icon(s) for s in SIZES]
    images[-1].save(OUT, format="ICO", sizes=[(s, s) for s in SIZES], append_images=images[:-1])
    print(f"已生成 {OUT}  ({os.path.getsize(OUT)} 字节)")
    # 顺手导出一张 PNG 预览
    png = os.path.splitext(OUT)[0] + ".png"
    images[-1].save(png)
    print(f"已生成预览 {png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
