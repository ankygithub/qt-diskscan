"""生成 DiskScan 程序图标（.ico 多尺寸）"""

from PIL import Image, ImageDraw
import math
import os

ICON_DIR = os.path.dirname(os.path.abspath(__file__))


def create_disk_icon(size: int) -> Image.Image:
    """绘制一个磁盘扫描主题图标。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 计算比例
    pad = int(size * 0.08)
    cx, cy = size // 2, size // 2
    outer_r = (size - 2 * pad) // 2
    inner_r = int(outer_r * 0.35)

    # 外圆 - 磁盘主体（蓝色渐变效果用纯色模拟）
    draw.ellipse(
        [cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r],
        fill=(52, 152, 219, 255),  # #3498db 蓝色
        outline=(41, 128, 185, 255),  # 略深的边框
        width=max(1, size // 64),
    )

    # 内圆 - 磁盘中心孔
    draw.ellipse(
        [cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r],
        fill=(255, 255, 255, 255),
        outline=(200, 200, 200, 255),
        width=max(1, size // 128),
    )

    # 扇区扫描线（模拟磁盘扇区）
    sector_count = 6
    for i in range(sector_count):
        angle = (2 * math.pi / sector_count) * i - math.pi / 2
        r1 = inner_r + int(outer_r * 0.08)
        r2 = outer_r - int(outer_r * 0.12)
        x1 = cx + int(r1 * math.cos(angle))
        y1 = cy + int(r1 * math.sin(angle))
        x2 = cx + int(r2 * math.cos(angle))
        y2 = cy + int(r2 * math.sin(angle))
        draw.line([(x1, y1), (x2, y2)], fill=(255, 255, 255, 180), width=max(1, size // 40))

    # 小圆点（模拟数据块）
    dot_r = max(1, size // 40)
    for i in range(3):
        angle = (2 * math.pi / 3) * i + math.pi / 6
        r = int(outer_r * 0.65)
        dx = cx + int(r * math.cos(angle))
        dy = cy + int(r * math.sin(angle))
        draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=(255, 255, 255, 200))

    return img


def main():
    os.makedirs(ICON_DIR, exist_ok=True)
    icon_path = os.path.join(ICON_DIR, "diskscan.ico")

    # 生成多种尺寸的图标
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    for sz in sizes:
        img = create_disk_icon(sz)
        images.append(img)

    # 保存为多尺寸 ICO
    images[0].save(
        icon_path,
        format="ICO",
        sizes=[(sz, sz) for sz in sizes],
        append_images=images[1:],
    )
    print(f"图标已生成: {icon_path}")
    print(f"包含尺寸: {sizes}")


if __name__ == "__main__":
    main()
