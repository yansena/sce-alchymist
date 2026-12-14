"""Gera as imagens do relatório a partir do logo original: python tools/gerar_assets.py caminho/logo.png"""
import os
import sys

from PIL import Image, ImageChops

origem = sys.argv[1]
destino = os.path.join(os.path.dirname(__file__), "..", "conciliador", "assets")
os.makedirs(destino, exist_ok=True)
im = Image.open(origem).convert("RGBA")
fundo = Image.new("RGBA", im.size, (255, 255, 255, 255))
base = Image.alpha_composite(fundo, im).convert("RGB")
bbox = ImageChops.invert(base.convert("L")).point(lambda v: 255 if v > 12 else 0).getbbox()
logo = base.crop(bbox)
margem = 12
logo = ImageChops.offset(logo, 0, 0)
canvas = Image.new("RGB", (logo.width + 2 * margem, logo.height + 2 * margem), "white")
canvas.paste(logo, (margem, margem))
logo = canvas

# logo para o cabeçalho (largura 360 px)
l = logo.resize((360, round(logo.height * 360 / logo.width)), Image.LANCZOS)
l.save(os.path.join(destino, "logo.png"), optimize=True)

# marca d'água para impressão/PDF (cabeçalho do Excel não tem transparência): logo clareado, sobre branco
w = logo.resize((560, round(logo.height * 560 / logo.width)), Image.LANCZOS)
claro = Image.blend(w, Image.new("RGB", w.size, "white"), 0.90)
claro.save(os.path.join(destino, "marca_dagua.png"), optimize=True)

# marca d'água para a tela (PNG com transparência: o texto das células continua visível por baixo)
a = w.convert("RGBA")
px = a.load()
for y in range(a.height):
    for x in range(a.width):
        r, g, b, _ = px[x, y]
        if r > 245 and g > 245 and b > 245:
            px[x, y] = (255, 255, 255, 0)
        else:
            px[x, y] = (r, g, b, 14)  # ~5% de opacidade
a.save(os.path.join(destino, "marca_dagua_tela.png"), optimize=True)
print({n: os.path.getsize(os.path.join(destino, n)) for n in os.listdir(destino)}, bbox)

# ícone do aplicativo (.ico com vários tamanhos): logo quadrado, fundo externo transparente
from PIL import ImageDraw

lado = max(logo.size)
quad = Image.new("RGBA", (lado, lado), (255, 255, 255, 255))
quad.paste(logo.convert("RGBA"), ((lado - logo.width) // 2, (lado - logo.height) // 2))
ImageDraw.floodfill(quad, (0, 0), (255, 255, 255, 0), thresh=24)
quad = quad.resize((256, 256), Image.LANCZOS)
quad.save(os.path.join(destino, "icone.ico"), format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
quad.resize((64, 64), Image.LANCZOS).save(os.path.join(destino, "icone_janela.png"), optimize=True)
print("icone.ico", os.path.getsize(os.path.join(destino, "icone.ico")))
