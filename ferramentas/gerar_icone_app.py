"""Gera o ícone adaptativo da app (fundo + desenho + versão monocromática), ao estilo do widget."""
import math, sys
from PIL import Image, ImageChops, ImageDraw, ImageFilter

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
    camada = Image.new("RGBA", (TAMANHO, TAMANHO), (90, 30, 0, 0))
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


def arredondar(forma, raio_dp):
    """Arredonda os cantos de uma forma: desfoca e volta a cortar a meio."""
    return forma.filter(ImageFilter.GaussianBlur(raio_dp * U)).point(lambda p: 255 if p > 127 else 0)



def tshirt(cx, ombros, largura_corpo=30, altura=33):
    m = mascara(); metade = largura_corpo / 2
    pontos = [
        (cx - 7, ombros), (cx - metade - 2, ombros), (cx - metade - 13, ombros + 9),
        (cx - metade - 7, ombros + 17), (cx - metade, ombros + 13), (cx - metade, ombros + altura),
        (cx + metade, ombros + altura), (cx + metade, ombros + 13), (cx + metade + 7, ombros + 17),
        (cx + metade + 13, ombros + 9), (cx + metade + 2, ombros),
        (cx + 7, ombros), (cx + 5, ombros + 3.5), (cx, ombros + 5), (cx - 5, ombros + 3.5),
    ]
    ImageDraw.Draw(m).polygon([(x * U, y * U) for x, y in pontos], fill=255)
    return arredondar(m, 0.9)



def sol_recortado(cx, cy, r):
    m = mascara(); d = ImageDraw.Draw(m)
    d.ellipse([(cx - r) * U, (cy - r) * U, (cx + r) * U, (cy + r) * U], fill=255)
    for k in range(8):
        a = k * math.pi / 4
        x0, y0 = cx + math.cos(a) * r * 1.45, cy + math.sin(a) * r * 1.45
        x1, y1 = cx + math.cos(a) * r * 1.85, cy + math.sin(a) * r * 1.85
        d.line([x0 * U, y0 * U, x1 * U, y1 * U], fill=255, width=int(r * 0.28 * U))
    return arredondar(m, 0.3)



def vapor(cx_lista, y_baixo, y_cima, espessura=2.6, amplitude=2.0):
    m = mascara(); d = ImageDraw.Draw(m)
    for cx in cx_lista:
        pontos = []
        for passo in range(60):
            t = passo / 59
            y = y_baixo + (y_cima - y_baixo) * t
            x = cx + amplitude * math.sin(t * 2 * math.pi)
            pontos.append((x * U, y * U))
        d.line(pontos, fill=255, width=int(espessura * U), joint="curve")
        for x, y in (pontos[0], pontos[-1]):
            r = espessura / 2 * U
            d.ellipse([x - r, y - r, x + r, y + r], fill=255)
    return m



def gerar(pasta):
    # --- fundo: gradiente de pôr do sol (âmbar -> coral), as cores da marca
    fundo = gradiente_vertical((255, 196, 77), (244, 96, 54), 0, 108)
    fundo.resize((FINAL, FINAL), Image.LANCZOS).save(f"{pasta}/icone_app_fundo.png")

    # --- desenho: t-shirt branca com o sol "estampado" em recorte e vapor a subir (a roupa a secar)
    frente = Image.new("RGBA", (TAMANHO, TAMANHO), (0, 0, 0, 0))
    forma_tshirt = ImageChops.subtract(tshirt(54, 47), sol_recortado(54, 64, 5.5))
    forma_vapor = vapor([45, 54, 63], 41, 25)
    sombra(frente, forma_tshirt, deslocamento=1.8, desfoque=2.5, opacidade=70)
    branco = Image.new("RGBA", (TAMANHO, TAMANHO), (255, 255, 255, 255))
    for forma, opacidade in ((forma_tshirt, 255), (forma_vapor, 215)):
        camada = branco.copy(); camada.putalpha(forma.point(lambda p, o=opacidade: p * o // 255))
        frente.alpha_composite(camada)
    frente.resize((FINAL, FINAL), Image.LANCZOS).save(f"{pasta}/icone_app_frente.png")

    # --- monocromático (ícones temáticos do Android 13+): só a silhueta
    silhueta = ImageChops.lighter(forma_tshirt, forma_vapor)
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
