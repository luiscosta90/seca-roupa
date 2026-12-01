"""Gera o ícone adaptativo da app (fundo + desenho + versão monocromática), ao estilo do widget."""
import math, sys
from PIL import Image, ImageDraw, ImageFilter

TAMANHO = 1296          # desenho em alta resolução (3 x 432)
FINAL = 432             # 108 dp em xxxhdpi
U = TAMANHO / 108.0     # unidades em dp (a zona segura é o círculo central de 66 dp)


def dp(*valores):
    return [v * U for v in valores]


def mascara():
    return Image.new("L", (TAMANHO, TAMANHO), 0)


def gradiente_vertical(cor_cima, cor_baixo, y0, y1):
    camada = Image.new("RGBA", (TAMANHO, TAMANHO))
    desenho = ImageDraw.Draw(camada)
    for y in range(TAMANHO):
        t = min(1, max(0, (y - y0 * U) / ((y1 - y0) * U)))
        cor = tuple(int(cor_cima[i] + (cor_baixo[i] - cor_cima[i]) * t) for i in range(3)) + (255,)
        desenho.line([(0, y), (TAMANHO, y)], fill=cor)
    return camada


def pintar(base, forma, cor_cima, cor_baixo, y0, y1):
    camada = gradiente_vertical(cor_cima, cor_baixo, y0, y1)
    base.alpha_composite(Image.composite(camada, Image.new("RGBA", camada.size, (0, 0, 0, 0)), forma))


def sombra(base, forma, deslocamento=1.6, desfoque=2.4, opacidade=80):
    m = forma.filter(ImageFilter.GaussianBlur(desfoque * U)).point(lambda p: p * opacidade // 255)
    camada = Image.new("RGBA", (TAMANHO, TAMANHO), (10, 30, 60, 0))
    camada.putalpha(m)
    base.alpha_composite(camada, (0, int(deslocamento * U)))


def sol(base, cx, cy, r):
    brilho = mascara()
    ImageDraw.Draw(brilho).ellipse(dp(cx - r * 1.5, cy - r * 1.5, cx + r * 1.5, cy + r * 1.5), fill=255)
    brilho = brilho.filter(ImageFilter.GaussianBlur(r * 0.4 * U)).point(lambda p: p * 120 // 255)
    camada = Image.new("RGBA", (TAMANHO, TAMANHO), (255, 196, 60, 0)); camada.putalpha(brilho)
    base.alpha_composite(camada)
    raios = mascara(); d = ImageDraw.Draw(raios)
    for k in range(8):
        a = k * math.pi / 4 + math.pi / 8
        x0, y0 = cx + math.cos(a) * r * 1.32, cy + math.sin(a) * r * 1.32
        x1, y1 = cx + math.cos(a) * r * 1.62, cy + math.sin(a) * r * 1.62
        w = r * 0.2
        d.line(dp(x0, y0, x1, y1), fill=255, width=int(w * U))
        for x, y in ((x0, y0), (x1, y1)):
            d.ellipse(dp(x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)
    pintar(base, raios, (255, 213, 79), (255, 167, 38), cy - r * 1.7, cy + r * 1.7)
    disco = mascara(); ImageDraw.Draw(disco).ellipse(dp(cx - r, cy - r, cx + r, cy + r), fill=255)
    pintar(base, disco, (255, 226, 122), (255, 159, 28), cy - r, cy + r)
    return raios, disco


def tshirt_forma(cx, topo):
    """T-shirt pendurada pelos ombros, centrada em cx, com os ombros na linha 'topo'."""
    m = mascara(); d = ImageDraw.Draw(m)
    pontos = [
        (cx - 8, topo), (cx - 17, topo), (cx - 28, topo + 8), (cx - 23, topo + 15),
        (cx - 16, topo + 11), (cx - 16, topo + 31), (cx + 16, topo + 31), (cx + 16, topo + 11),
        (cx + 23, topo + 15), (cx + 28, topo + 8), (cx + 17, topo), (cx + 8, topo),
        (cx + 5, topo + 3.8), (cx, topo + 5.2), (cx - 5, topo + 3.8),
    ]
    d.polygon([(x * U, y * U) for x, y in pontos], fill=255)
    return m.filter(ImageFilter.GaussianBlur(0.25 * U)).point(lambda p: 255 if p > 127 else 0)


def gota_forma(cx, topo, largura):
    m = mascara(); d = ImageDraw.Draw(m); r = largura / 2
    base_y = topo + largura * 1.45
    d.ellipse(dp(cx - r, base_y - 2 * r, cx + r, base_y), fill=255)
    d.polygon([(cx * U, topo * U), ((cx - r * 0.93) * U, (base_y - r * 1.3) * U),
               ((cx + r * 0.93) * U, (base_y - r * 1.3) * U)], fill=255)
    return m


def estendal_forma(x0, x1, y, espessura):
    m = mascara(); ImageDraw.Draw(m).line(dp(x0, y, x1, y), fill=255, width=int(espessura * U))
    return m


def mola_forma(cx, y):
    m = mascara()
    ImageDraw.Draw(m).rounded_rectangle(dp(cx - 1.6, y - 4, cx + 1.6, y + 4), radius=1 * U, fill=255)
    return m


def gerar(pasta):
    # --- fundo: céu azul em gradiente
    fundo = gradiente_vertical((93, 177, 245), (35, 102, 196), 0, 108)
    fundo.resize((FINAL, FINAL), Image.LANCZOS).save(f"{pasta}/icone_app_fundo.png")

    # --- desenho: t-shirt a secar num estendal, com sol e uma gota (dentro do círculo seguro de 66 dp)
    frente = Image.new("RGBA", (TAMANHO, TAMANHO), (0, 0, 0, 0))
    raios, disco = sol(frente, 39, 31, 6)
    forma_estendal = estendal_forma(24, 84, 41, 1.1)
    pintar(frente, forma_estendal, (235, 242, 250), (235, 242, 250), 40, 42)
    forma_tshirt = tshirt_forma(57, 41)
    sombra(frente, forma_tshirt)
    pintar(frente, forma_tshirt, (255, 255, 255), (208, 222, 240), 41, 72)
    formas_molas = [mola_forma(57 - 13, 41), mola_forma(57 + 13, 41)]
    for forma_mola in formas_molas:
        pintar(frente, forma_mola, (255, 183, 77), (230, 126, 34), 37, 45)
    forma_gota = gota_forma(57, 74, 6.5)
    sombra(frente, forma_gota, deslocamento=1, desfoque=1.5)
    pintar(frente, forma_gota, (178, 235, 255), (64, 196, 255), 74, 84)
    frente.resize((FINAL, FINAL), Image.LANCZOS).save(f"{pasta}/icone_app_frente.png")

    # --- monocromático (ícones temáticos do Android 13+): só a silhueta
    silhueta = Image.new("L", (TAMANHO, TAMANHO), 0)
    for parte in (raios, disco, forma_estendal, forma_tshirt, forma_gota, *formas_molas):
        silhueta = Image.composite(Image.new("L", silhueta.size, 255), silhueta, parte)
    mono = Image.new("RGBA", (TAMANHO, TAMANHO), (255, 255, 255, 0)); mono.putalpha(silhueta)
    mono.resize((FINAL, FINAL), Image.LANCZOS).save(f"{pasta}/icone_app_mono.png")

    # --- pré-visualização: como fica com máscara redonda e com cantos arredondados
    composto = fundo.copy(); composto.alpha_composite(frente)
    pre = Image.new("RGBA", (TAMANHO * 2 + 60, TAMANHO + 40), (30, 34, 41, 255))
    for i, raio in enumerate((TAMANHO // 2, int(TAMANHO * 0.22))):
        m = mascara(); ImageDraw.Draw(m).rounded_rectangle([0, 0, TAMANHO - 1, TAMANHO - 1], radius=raio, fill=255)
        recortado = Image.new("RGBA", composto.size, (0, 0, 0, 0)); recortado.paste(composto, (0, 0), m)
        pre.alpha_composite(recortado, (20 + i * (TAMANHO + 20), 20))
    pre.resize((pre.width // 4, pre.height // 4), Image.LANCZOS).save(f"{pasta}/pre_visualizacao_icone.png")


gerar(sys.argv[1])
