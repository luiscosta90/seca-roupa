# -*- coding: utf-8 -*-
"""
Widget de previsão do tempo (5 dias) para o ambiente de trabalho do Windows.
Grelha horizontal: uma coluna por dia, com ícone, temperaturas, vento (rajada) e chuva.
Fontes: AccuWeather (tempo geral, opcional) + Open-Meteo (previsão e vento, em nós)
+ observação real do aeroporto de Lisboa (METAR) sobreposta ao ícone de hoje.
Só usa a biblioteca padrão do Python (não é preciso instalar nada com pip).

Clique direito no widget: Atualizar / Sempre visível / Iniciar com o Windows / Sair.
Arrastar com o botão esquerdo para mudar de posição (a posição fica guardada).
Passar o rato sobre um ícone mostra a descrição do tempo.
Clicar num dia (ícone ou nome) mostra o detalhe de 4 em 4 horas; novo clique volta.
"""
import datetime
import math
import json
import os
import queue
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

VERSAO_PROGRAMA = "2026.12.03.27"  # aumenta a cada versão publicada (ano.mês.dia.número)
VERSAO_CACHE = 2  # muda quando a estrutura do cache.json muda

# Atualização automática: o widget verifica este endereço ao arrancar e de 6 em 6 horas.
URL_ATUALIZACOES = os.environ.get(  # a variável de ambiente só serve para testes
    "WIDGET_TEMPO_URL_ATUALIZACOES",
    "https://raw.githubusercontent.com/luiscosta90/seca-roupa/main/")
INTERVALO_VERIFICACAO_ATUALIZACAO_HORAS = 6
# 2.º caminho, se o DNS não resolver raw.githubusercontent.com (aconteceu num dos PCs)
URL_ATUALIZACOES_ALTERNATIVO = "https://api.github.com/repos/luiscosta90/seca-roupa/contents/"

# ---------------------------------------------------------------- pastas e ficheiros

if getattr(sys, "frozen", False):  # executável (PyInstaller): o programa é o .exe
    PASTA_PROGRAMA = os.path.dirname(sys.executable)
else:
    PASTA_PROGRAMA = os.path.dirname(os.path.abspath(__file__))

# Configuração, cache e registo de erros ficam em %APPDATA%\WidgetTempo (Windows).
# Fora do Windows ficam ao lado do programa.
if os.environ.get("APPDATA"):
    PASTA_DADOS = os.path.join(os.environ["APPDATA"], "WidgetTempo")
else:
    PASTA_DADOS = PASTA_PROGRAMA
os.makedirs(PASTA_DADOS, exist_ok=True)

# Migração: ficheiros de versões antigas, guardados ao lado do programa
if os.path.normcase(PASTA_DADOS) != os.path.normcase(PASTA_PROGRAMA):
    for nome_ficheiro in ("config.json", "cache.json", "erro.log"):
        caminho_antigo = os.path.join(PASTA_PROGRAMA, nome_ficheiro)
        caminho_novo = os.path.join(PASTA_DADOS, nome_ficheiro)
        if os.path.exists(caminho_antigo) and not os.path.exists(caminho_novo):
            try:
                import shutil
                shutil.copy2(caminho_antigo, caminho_novo)
                os.remove(caminho_antigo)
            except Exception:
                pass

CAMINHO_CONFIG = os.path.join(PASTA_DADOS, "config.json")
CAMINHO_CACHE = os.path.join(PASTA_DADOS, "cache.json")
CAMINHO_REGISTO_ERROS = os.path.join(PASTA_DADOS, "erro.log")
CAMINHO_REGISTO_ATUALIZACOES = os.path.join(PASTA_DADOS, "atualizacoes.log")  # antigo
CAMINHO_REGISTO = os.path.join(PASTA_DADOS, "widget.log")        # registo de tudo o que acontece
CAMINHO_REGISTO_ANTERIOR = os.path.join(PASTA_DADOS, "widget_anterior.log")
TAMANHO_MAXIMO_REGISTO = 200 * 1024  # bytes; ao passar disto, começa um ficheiro novo

CONFIG_POR_OMISSAO = {
    "nome_local": "Prior Velho",
    "latitude": 38.7908,
    "longitude": -9.1217,
    "accuweather_api_key": "",
    "accuweather_location_key": "",
    "modelo_vento": "gfs_seamless",
    "intervalo_minutos": 60,
    "sempre_visivel": False,
    "posicao": None,
    "estacao_metar": "LPPT",
    "area_aviso_ipma": "LSB",  # zona de avisos do IPMA (LSB = distrito de Lisboa)
    "tema": "automatico",      # automatico (segue o Windows), escuro ou claro
}

# Cores dos dois temas (as mesmas da app web Seca Roupa)
PALETAS = {
    "escuro": {
        "fundo": "#17181c", "fundo_hoje": "#2b2c32", "dica": "#33353c", "marca": "#ff7a4d",
        "secagem": {5: "#2f2e24", 6: "#3a3622", 7: "#463e20", 8: "#52461d", 9: "#5f4f1a", 10: "#6d5916"},
        "texto_secagem": "#ffd98a", "texto": "#edebe8", "texto_apagado": "#8e8c94",
        "laranja": "#f2a33a", "azul": "#5cc8ff", "vermelho": "#ff7b72",
    },
    "claro": {
        "fundo": "#faf6f1", "fundo_hoje": "#f0e8df", "dica": "#ffffff", "marca": "#f05a2a",
        "secagem": {5: "#fff6dd", 6: "#ffefc4", 7: "#ffe7a8", 8: "#ffde8a", 9: "#ffd46c", 10: "#ffc94f"},
        "texto_secagem": "#8a4b00", "texto": "#26211d", "texto_apagado": "#7a7068",
        "laranja": "#c46f00", "azul": "#0a7bc2", "vermelho": "#cc3a30",
    },
}


def tema_do_windows():
    """'claro' ou 'escuro', conforme o modo das aplicações nas definições do Windows."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as chave:
            usa_tema_claro, _ = winreg.QueryValueEx(chave, "AppsUseLightTheme")
        return "claro" if usa_tema_claro else "escuro"
    except Exception:
        return "escuro"


def tema_escolhido(config):
    preferencia = config.get("tema", "automatico")
    return preferencia if preferencia in PALETAS else tema_do_windows()

# ---------------------------------------------------------------- utilitários

def ler_json(caminho, valor_se_falhar):
    try:
        with open(caminho, "r", encoding="utf-8") as ficheiro:
            return json.load(ficheiro)
    except Exception:
        return valor_se_falhar


def gravar_json(caminho, conteudo):
    with open(caminho, "w", encoding="utf-8") as ficheiro:
        json.dump(conteudo, ficheiro, ensure_ascii=False, indent=2)


def ler_config():
    config = dict(CONFIG_POR_OMISSAO)
    config_guardada = ler_json(CAMINHO_CONFIG, {})
    if isinstance(config_guardada, dict):
        config.update(config_guardada)
    return config


def ler_cache():
    """Lê o cache.json; se for de outra versão ou estiver estragado, começa vazio."""
    cache_guardada = ler_json(CAMINHO_CACHE, {})
    if not isinstance(cache_guardada, dict) or cache_guardada.get("versao") != VERSAO_CACHE:
        return {"versao": VERSAO_CACHE}
    return cache_guardada


def dias_da_cache(cache, fonte_previsao):
    """Lista de dias guardada para uma fonte ('accuweather' ou 'open_meteo'); [] se não houver."""
    seccao_da_fonte = cache.get(fonte_previsao)
    if not isinstance(seccao_da_fonte, dict):
        return []
    dias_previstos = seccao_da_fonte.get("dias")
    return dias_previstos if isinstance(dias_previstos, list) else []


def pedir_json(url, cabecalhos_extra=None):
    cabecalhos = {"User-Agent": "WidgetTempo/1.0"}
    cabecalhos.update(cabecalhos_extra or {})
    pedido = urllib.request.Request(url, headers=cabecalhos)
    with urllib.request.urlopen(pedido, timeout=20) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


NOMES_DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]


def nome_do_dia(data_iso):
    data = datetime.date.fromisoformat(data_iso[:10])
    if data == datetime.date.today():
        return "Hoje"
    return f"{NOMES_DIAS_SEMANA[data.weekday()]} {data.day:02d}"


RUMOS = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]


def rumo_do_vento(direcao_graus):
    if direcao_graus is None:
        return "—"
    return RUMOS[int((direcao_graus % 360) / 45 + 0.5) % 8]


def formatar_numero(valor, sufixo=""):
    if valor is None:
        return "—"
    return f"{round(valor)}{sufixo}"

# ---------------------------------------------------------------- tipos de tempo
# Categorias de ícone: sol, parcial, nublado, aguaceiros, chuva, trovoada, nevoeiro, neve,
# lua, lua_parcial

CODIGOS_WMO = {  # códigos WMO usados pela Open-Meteo: (descrição, ícone)
    0: ("Céu limpo", "sol"), 1: ("Pouco nublado", "parcial"),
    2: ("Parcialmente nublado", "parcial"), 3: ("Nublado", "nublado"),
    45: ("Nevoeiro", "nevoeiro"), 48: ("Nevoeiro", "nevoeiro"),
    51: ("Chuvisco fraco", "chuva"), 53: ("Chuvisco", "chuva"), 55: ("Chuvisco forte", "chuva"),
    56: ("Chuvisco gelado", "chuva"), 57: ("Chuvisco gelado", "chuva"),
    61: ("Chuva fraca", "chuva"), 63: ("Chuva", "chuva"), 65: ("Chuva forte", "chuva"),
    66: ("Chuva gelada", "chuva"), 67: ("Chuva gelada", "chuva"),
    71: ("Neve fraca", "neve"), 73: ("Neve", "neve"), 75: ("Neve forte", "neve"),
    77: ("Grãos de neve", "neve"),
    80: ("Aguaceiros fracos", "aguaceiros"), 81: ("Aguaceiros", "aguaceiros"),
    82: ("Aguaceiros fortes", "aguaceiros"),
    85: ("Aguaceiros de neve", "neve"), 86: ("Aguaceiros de neve", "neve"),
    95: ("Trovoada", "trovoada"), 96: ("Trovoada c/ granizo", "trovoada"),
    99: ("Trovoada c/ granizo", "trovoada"),
}


def icone_accuweather(numero_icone):
    """Converte o número de ícone do AccuWeather (1–44) numa categoria."""
    if numero_icone in (1, 2, 30, 31, 32, 33, 34):
        return "sol"
    if numero_icone in (3, 4, 5, 35, 36, 37):
        return "parcial"
    if numero_icone == 11:
        return "nevoeiro"
    if numero_icone in (12, 13, 14, 39, 40):
        return "aguaceiros"
    if numero_icone in (18, 26, 29):
        return "chuva"
    if numero_icone in (15, 16, 17, 41, 42):
        return "trovoada"
    if numero_icone in (19, 20, 21, 22, 23, 24, 25, 43, 44):
        return "neve"
    return "nublado"

# ---------------------------------------------------------------- Open-Meteo

HORAS_INICIO_BLOCOS = (0, 4, 8, 12, 16, 20)
ICONE_DE_NOITE = {"sol": "lua", "parcial": "lua_parcial", "aguaceiros": "chuva"}


def blocos_4h_por_dia(resposta_open_meteo):
    """Detalhe de cada dia em blocos de 4 h: ícone e temperatura no início do bloco,
    vento/rajada/probabilidade máximos do bloco e chuva total (mm)."""
    previsao_horaria = resposta_open_meteo.get("hourly") or {}
    instantes = previsao_horaria.get("time") or []

    def valor_horario(variavel, posicao):
        valores = previsao_horaria.get(variavel) or []
        return valores[posicao] if posicao < len(valores) else None

    blocos_por_data = {}
    for posicao_inicio, instante in enumerate(instantes):
        hora = int(instante[11:13])
        if hora not in HORAS_INICIO_BLOCOS:
            continue
        posicoes_do_bloco = range(posicao_inicio, min(posicao_inicio + 4, len(instantes)))

        def maximo_no_bloco(variavel):
            valores = [valor_horario(variavel, p) for p in posicoes_do_bloco]
            return max((v for v in valores if v is not None), default=None)

        chuva_mm = sum(v for v in (valor_horario("precipitation", p) for p in posicoes_do_bloco)
                       if v is not None)
        descricao, icone = CODIGOS_WMO.get(valor_horario("weather_code", posicao_inicio),
                                           ("—", "nublado"))
        if valor_horario("is_day", posicao_inicio) == 0:
            icone = ICONE_DE_NOITE.get(icone, icone)
        blocos_por_data.setdefault(instante[:10], []).append({
            "hora": f"{hora:02d}h",
            "icone": icone,
            "descricao": descricao,
            "temperatura": valor_horario("temperature_2m", posicao_inicio),
            "vento_nos": maximo_no_bloco("wind_speed_10m"),
            "rajada_nos": maximo_no_bloco("wind_gusts_10m"),
            "prob_chuva": maximo_no_bloco("precipitation_probability"),
            "chuva_mm": round(chuva_mm, 1),
        })
    return blocos_por_data


CODIGOS_NEVOEIRO = (45, 48)
NEVOEIRO_PROB_CHUVA_MAXIMA_SO_ICONE = 10  # %: até aqui, o detalhe mostra só 🌫️ em vez da chuva


def horas_de_nevoeiro_por_dia(resposta_open_meteo):
    """Para cada dia, as horas com nevoeiro previsto (códigos WMO 45 e 48)."""
    previsao_horaria = resposta_open_meteo.get("hourly") or {}
    codigos = previsao_horaria.get("weather_code") or []
    horas_por_data = {}
    for posicao, instante in enumerate(previsao_horaria.get("time") or []):
        if posicao < len(codigos) and codigos[posicao] in CODIGOS_NEVOEIRO:
            horas_por_data.setdefault(instante[:10], []).append(int(instante[11:13]))
    return horas_por_data


def texto_horas_de_nevoeiro(horas):
    """[6, 7, 8, 9, 20] -> 'das 6h às 10h e das 20h às 21h'."""
    intervalos, inicio, anterior = [], None, None
    for hora in sorted(horas):
        if inicio is None:
            inicio = anterior = hora
        elif hora == anterior + 1:
            anterior = hora
        else:
            intervalos.append((inicio, anterior + 1))
            inicio = anterior = hora
    if inicio is not None:
        intervalos.append((inicio, anterior + 1))
    return " e ".join(f"das {inicio}h às {fim}h" for inicio, fim in intervalos)


# Melhor dia para secar roupa na rua (mesma regra da app Seca Roupa).
# Uma hora conta como "seca" se for de dia, sem chuva prevista (< 0,1 mm), com probabilidade
# de chuva até 20% e humidade < 85%. O potencial de secagem de um período é a soma da
# evaporação de roupa molhada (Penman para água livre, sol direto a contar o dobro) dessas
# horas, em mm. Score = 10 × mm ÷ 3 (máximo 10). Um dia é bom com pelo menos 4 horas secas
# seguidas e score >= 5; muito bom com score >= 8.
SECAGEM_PROB_CHUVA_MAXIMA = 20      # %
SECAGEM_CHUVA_MAXIMA_MM = 0.1       # mm por hora
SECAGEM_HUMIDADE_MAXIMA = 85        # % (exclusive)
SECAGEM_HORAS_MINIMAS = 4
SECAGEM_MILIMETROS_DE_REFERENCIA = 3.0   # um dia de verão excelente em Lisboa = score 10
SECAGEM_SCORE_MINIMO = 5                 # a partir daqui o dia é bom (amarelo suave)
SECAGEM_SCORE_MUITO_BOM = 8              # (referência) a partir daqui o dia é muito bom


def arredondar_score(score):
    """Arredonda às unidades como a app web (6,5 -> 7). O round() do Python daria 6."""
    return int(math.floor(score + 0.5))


def evaporacao_penman_numa_hora(temperatura_graus, humidade_relativa, vento_nos,
                                radiacao_direta, radiacao_difusa):
    """Evaporação de uma superfície molhada numa hora, em mm (Penman para água livre,
    forma de Shuttleworth). O sol direto conta o dobro do difuso; 70 % da radiação fica
    como radiação líquida. É a mesma fórmula da app Seca Roupa."""
    calor_latente_vaporizacao = 2.45   # MJ/kg
    constante_psicrometrica = 0.066    # kPa/°C, perto do nível do mar
    pressao_saturacao = 0.6108 * math.exp(17.27 * temperatura_graus / (temperatura_graus + 237.3))
    pressao_vapor = pressao_saturacao * humidade_relativa / 100.0
    declive_pressao_saturacao = 4098.0 * pressao_saturacao / (temperatura_graus + 237.3) ** 2
    vento_dois_metros = vento_nos * 0.5144 * 0.748      # m/s, de 10 m para 2 m de altura
    radiacao_efetiva = 0.7 * (radiacao_direta + 0.5 * radiacao_difusa)   # W/m²
    radiacao_megajoules_hora = radiacao_efetiva * 3600.0 / 1_000_000.0
    parcela_do_sol = (declive_pressao_saturacao / (declive_pressao_saturacao + constante_psicrometrica)
                      * radiacao_megajoules_hora / calor_latente_vaporizacao)
    parcela_do_ar_e_vento = (constante_psicrometrica / (declive_pressao_saturacao + constante_psicrometrica)
                             * 6.43 * (1 + 0.536 * vento_dois_metros)
                             * max(0.0, pressao_saturacao - pressao_vapor)
                             / calor_latente_vaporizacao / 24.0)
    return max(0.0, parcela_do_sol + parcela_do_ar_e_vento)


def periodo_secagem_por_dia(resposta_open_meteo):
    """Para cada dia: melhor período contínuo de horas secas e o seu potencial (mm)."""
    previsao_horaria = resposta_open_meteo.get("hourly") or {}
    instantes = previsao_horaria.get("time") or []

    def valor_horario(variavel, posicao):
        valores = previsao_horaria.get(variavel) or []
        return valores[posicao] if posicao < len(valores) else None

    inicio_hora_atual = datetime.datetime.now().replace(minute=0, second=0, microsecond=0)
    melhor_por_data, periodo_atual_por_data = {}, {}
    for posicao, instante in enumerate(instantes):
        data_iso, hora = instante[:10], int(instante[11:13])
        hora_ja_passou = datetime.datetime.fromisoformat(instante) < inicio_hora_atual
        chuva_mm = valor_horario("precipitation", posicao) or 0
        prob_chuva = valor_horario("precipitation_probability", posicao) or 0
        humidade = valor_horario("relative_humidity_2m", posicao)
        hora_seca = (valor_horario("is_day", posicao) == 1 and not hora_ja_passou
                     and chuva_mm < SECAGEM_CHUVA_MAXIMA_MM
                     and prob_chuva <= SECAGEM_PROB_CHUVA_MAXIMA
                     and humidade is not None and humidade < SECAGEM_HUMIDADE_MAXIMA)
        if not hora_seca:
            periodo_atual_por_data[data_iso] = None
            continue
        periodo = periodo_atual_por_data.get(data_iso)
        if periodo is None:
            periodo = {"hora_inicio": hora, "hora_fim": hora, "horas": 0, "potencial_mm": 0.0,
                       "horas_de_sol": 0.0, "humidade_minima": 100.0, "soma_vento_nos": 0.0}
            periodo_atual_por_data[data_iso] = periodo
        periodo["horas"] += 1
        periodo["hora_fim"] = hora + 1
        temperatura = valor_horario("temperature_2m", posicao)
        periodo["horas_de_sol"] += (valor_horario("sunshine_duration", posicao) or 0) / 3600
        periodo["humidade_minima"] = min(periodo["humidade_minima"], humidade)
        periodo["soma_vento_nos"] += valor_horario("wind_speed_10m", posicao) or 0
        periodo["potencial_mm"] += evaporacao_penman_numa_hora(
            15.0 if temperatura is None else temperatura, humidade,
            valor_horario("wind_speed_10m", posicao) or 0,
            valor_horario("direct_radiation", posicao) or 0,
            valor_horario("diffuse_radiation", posicao) or 0)
        melhor = melhor_por_data.get(data_iso)
        if melhor is None or periodo["potencial_mm"] > melhor["potencial_mm"]:
            melhor_por_data[data_iso] = dict(periodo)
    for periodo in melhor_por_data.values():
        periodo["score"] = min(10.0, 10.0 * periodo["potencial_mm"] / SECAGEM_MILIMETROS_DE_REFERENCIA)
        periodo["dia_bom"] = (periodo["horas"] >= SECAGEM_HORAS_MINIMAS
                              and periodo["score"] >= SECAGEM_SCORE_MINIMO)
    return melhor_por_data


def indice_melhor_dia_secagem(dias):
    """Índice do melhor dia para secar roupa: o dia bom com a nota mais alta (a que se vê,
    arredondada); em empate, o mais próximo. None se nenhum for bom."""
    indice_melhor = None
    for indice_dia, dia in enumerate(dias):
        periodo = dia.get("secagem")
        if not periodo or not periodo.get("dia_bom") or periodo.get("score") is None:
            continue
        if (indice_melhor is None or arredondar_score(periodo["score"])
                > arredondar_score(dias[indice_melhor]["secagem"]["score"])):
            indice_melhor = indice_dia
    return indice_melhor


def explicacao_melhor_dia(dias, indice_melhor):
    """Explica, em linguagem física, porque é que o melhor dia seca melhor: compara-o com o
    segundo melhor, destaca os 1 ou 2 fatores com mais diferença (sol, ar seco, brisa, horas)
    e termina com as condições do próprio dia. Mesma lógica da app web."""
    melhor_dia = dias[indice_melhor]
    melhor = melhor_dia["secagem"]
    janela = f"das {melhor['hora_inicio']}h às {melhor['hora_fim']}h"

    def vento_medio(periodo):
        if periodo.get("soma_vento_nos") is None:
            return None   # previsão guardada por uma versão antiga, sem este campo
        return periodo["soma_vento_nos"] / max(1, periodo["horas"])

    tem_humidade = melhor.get("humidade_minima") is not None
    tem_brisa = vento_medio(melhor) is not None
    humidade_melhor = round(melhor["humidade_minima"]) if tem_humidade else None
    brisa_melhor = round(vento_medio(melhor)) if tem_brisa else None
    partes_condicoes = ([f"humidade mín. {humidade_melhor}%"] if tem_humidade else []) + \
                       ([f"brisa de {brisa_melhor} nós"] if tem_brisa else [])
    condicoes = f"Ar com {' e '.join(partes_condicoes)}." if partes_condicoes else ""
    nota = arredondar_score(melhor["score"])
    outros = [dia for indice_dia, dia in enumerate(dias)
              if indice_dia != indice_melhor and (dia.get("secagem") or {}).get("score") is not None]
    empatados = [dia["nome_dia"] for dia in outros
                 if dia["secagem"].get("dia_bom") and arredondar_score(dia["secagem"]["score"]) == nota]
    if empatados:
        return (f"👕 Empatado com {' e '.join(empatados)} ({nota}/10): escolhido o mais próximo,\n"
                f"{janela}, com {round(melhor.get('horas_de_sol', 0))}h de sol direto. {condicoes}")
    if not outros:
        return f"👕 Sol direto durante {round(melhor.get('horas_de_sol', 0))}h, {janela}.\n{condicoes}"
    segundo_dia = max(outros, key=lambda dia: dia["secagem"]["score"])
    segundo = segundo_dia["secagem"]
    fatores = []  # (peso, tipo, texto)
    diferenca_sol = (melhor["horas_de_sol"] - segundo["horas_de_sol"]
                     if melhor.get("horas_de_sol") is not None and segundo.get("horas_de_sol") is not None else 0)
    if diferenca_sol >= 1:
        fatores.append((diferenca_sol / 2, "sol", f"mais sol direto ({round(melhor['horas_de_sol'])}h contra "
                                                  f"{round(segundo['horas_de_sol'])}h)"))
    diferenca_humidade = (segundo["humidade_minima"] - melhor["humidade_minima"]
                          if tem_humidade and segundo.get("humidade_minima") is not None else 0)
    if diferenca_humidade >= 5:
        fatores.append((diferenca_humidade / 10, "humidade", f"ar mais seco (humidade mín. {humidade_melhor}% "
                                                             f"contra {round(segundo['humidade_minima'])}%)"))
    diferenca_vento_kmh = ((vento_medio(melhor) - vento_medio(segundo)) * 1.852
                           if tem_brisa and vento_medio(segundo) is not None else 0)
    if diferenca_vento_kmh >= 3:
        fatores.append((diferenca_vento_kmh / 5, "brisa", f"mais brisa ({brisa_melhor} nós contra "
                                                          f"{round(vento_medio(segundo))} nós)"))
    diferenca_horas = melhor["horas"] - segundo["horas"]
    if diferenca_horas >= 2:
        fatores.append((diferenca_horas / 2, "horas", f"mais horas secas seguidas ({melhor['horas']}h contra "
                                                      f"{segundo['horas']}h)"))
    fatores.sort(key=lambda fator: -fator[0])
    if not fatores:
        return (f"👕 Condições parecidas às de {segundo_dia['nome_dia']}, mas um pouco melhores no conjunto,\n"
                f"{janela}. {condicoes}")
    escolhidos = fatores[:2]
    tipos_ditos = {tipo for _, tipo, _ in escolhidos}
    texto_fatores = " e ".join(texto for _, _, texto in escolhidos)
    # no fim, só as condições que ainda não foram ditas (sem repetir humidade ou brisa)
    partes_finais = []
    if "humidade" not in tipos_ditos and tem_humidade:
        partes_finais.append(f"humidade mín. {humidade_melhor}%")
    if "brisa" not in tipos_ditos and tem_brisa:
        partes_finais.append(f"brisa de {brisa_melhor} nós")
    if len(partes_finais) == 2:
        final = f" Ar com {' e '.join(partes_finais)}."
    elif partes_finais:
        final = f" {partes_finais[0][0].upper()}{partes_finais[0][1:]}."
    else:
        final = ""
    return (f"👕 {texto_fatores[0].upper()}{texto_fatores[1:]}\n"
            f"do que {segundo_dia['nome_dia']}, {janela}.{final}")


def motivos_por_dia(resposta_open_meteo):
    """Para cada dia, as horas de dia ainda por vir: quantas, quais têm chuva provável,
    quantas são muito húmidas. Servem para dizer porque é que um dia não é bom."""
    previsao_horaria = resposta_open_meteo.get("hourly") or {}

    def valor_horario(variavel, posicao):
        valores = previsao_horaria.get(variavel) or []
        return valores[posicao] if posicao < len(valores) else None

    inicio_hora_atual = datetime.datetime.now().replace(minute=0, second=0, microsecond=0)
    motivos_por_data = {}
    for posicao, instante in enumerate(previsao_horaria.get("time") or []):
        if valor_horario("is_day", posicao) != 1 or datetime.datetime.fromisoformat(instante) < inicio_hora_atual:
            continue
        motivos = motivos_por_data.setdefault(instante[:10], {
            "horas_de_dia": 0, "horas_com_chuva": [], "probabilidade_maxima": 0, "horas_humidas": 0})
        probabilidade = valor_horario("precipitation_probability", posicao) or 0
        motivos["horas_de_dia"] += 1
        if ((valor_horario("precipitation", posicao) or 0) >= SECAGEM_CHUVA_MAXIMA_MM
                or probabilidade > SECAGEM_PROB_CHUVA_MAXIMA):
            motivos["horas_com_chuva"].append(int(instante[11:13]))
            motivos["probabilidade_maxima"] = max(motivos["probabilidade_maxima"], probabilidade)
        humidade = valor_horario("relative_humidity_2m", posicao)
        if humidade is None or humidade >= SECAGEM_HUMIDADE_MAXIMA:
            motivos["horas_humidas"] += 1
    return motivos_por_data


def explicacao_do_dia(dias, indice_dia, indice_melhor):
    """Veredicto curto para o título do detalhe e uma frase com o porquê (mesma lógica
    da app web): melhor dia, dá para estender, ou não recomendado e o motivo principal."""
    dia = dias[indice_dia]
    periodo = dia.get("secagem")
    if "motivos" not in dia:   # previsão guardada por uma versão antiga: só a nota
        if periodo and periodo.get("score") is not None:
            return f"Secar roupa {arredondar_score(periodo['score'])}/10 · {periodo['hora_inicio']}h–{periodo['hora_fim']}h", ""
        return "Sem horas secas.", ""
    motivos = dia["motivos"]
    if motivos is None:
        return "As horas de sol deste dia já passaram.", ""
    nota = f"{arredondar_score(periodo['score'])}/10" if periodo and periodo.get("score") is not None else "0/10"
    # a sugestão vem primeiro (o que fazer); o porquê fica na frase a seguir
    sugestao = (f"Estende às {periodo['hora_inicio']}h, recolhe até às {periodo['hora_fim']}h · {nota}"
                if periodo else "")
    if indice_dia == indice_melhor:
        return (f"{sugestao}",
                explicacao_melhor_dia(dias, indice_melhor).replace("👕 ", "", 1))
    if periodo and periodo.get("dia_bom") and indice_melhor is not None:
        melhor_dia = dias[indice_melhor]
        melhor = melhor_dia["secagem"]
        if arredondar_score(periodo["score"]) == arredondar_score(melhor["score"]):
            frase = f"Tão bom como {melhor_dia['nome_dia']}, que fica marcado por ser mais cedo."
        else:
            diferencas = []  # (peso, texto)
            if (melhor.get("horas_de_sol") is not None and periodo.get("horas_de_sol") is not None
                    and melhor["horas_de_sol"] - periodo["horas_de_sol"] >= 1):
                diferencas.append(((melhor["horas_de_sol"] - periodo["horas_de_sol"]) / 2,
                                   f"menos sol direto ({round(periodo['horas_de_sol'])}h contra "
                                   f"{round(melhor['horas_de_sol'])}h)"))
            if (melhor.get("humidade_minima") is not None and periodo.get("humidade_minima") is not None
                    and periodo["humidade_minima"] - melhor["humidade_minima"] >= 5):
                diferencas.append(((periodo["humidade_minima"] - melhor["humidade_minima"]) / 10,
                                   f"ar mais húmido (mín. {round(periodo['humidade_minima'])}% contra "
                                   f"{round(melhor['humidade_minima'])}%)"))
            if melhor.get("soma_vento_nos") is not None and periodo.get("soma_vento_nos") is not None:
                vento_dia = periodo["soma_vento_nos"] / max(1, periodo["horas"])
                vento_melhor = melhor["soma_vento_nos"] / max(1, melhor["horas"])
                if (vento_melhor - vento_dia) * 1.852 >= 3:
                    diferencas.append(((vento_melhor - vento_dia) * 1.852 / 5,
                                       f"menos brisa ({round(vento_dia)} nós contra {round(vento_melhor)} nós)"))
            if melhor["horas"] - periodo["horas"] >= 2:
                diferencas.append(((melhor["horas"] - periodo["horas"]) / 2,
                                   f"menos horas secas seguidas ({periodo['horas']}h contra {melhor['horas']}h)"))
            diferencas.sort(key=lambda diferenca: -diferenca[0])
            frase = (f"Seca mais devagar do que {melhor_dia['nome_dia']}: {diferencas[0][1]}."
                     if diferencas else f"Seca bem, só um pouco mais devagar do que {melhor_dia['nome_dia']}.")
            if indice_melhor > indice_dia:
                frase += f" Se puderes, espera por {melhor_dia['nome_dia']}."
        return f"✓ {sugestao}", frase
    # não recomendado: o motivo principal
    horas_com_chuva = motivos["horas_com_chuva"]
    if len(horas_com_chuva) >= 2 or (not periodo and horas_com_chuva):
        probabilidade = (f" (até {round(motivos['probabilidade_maxima'])}%)"
                         if motivos["probabilidade_maxima"] else "")
        frase = f"Chuva provável das {min(horas_com_chuva)}h às {max(horas_com_chuva) + 1}h{probabilidade}."
    elif motivos["horas_humidas"] >= motivos["horas_de_dia"] / 2:
        frase = "Humidade acima de 85% grande parte do dia:\no ar quase não absorve a água da roupa."
    elif not periodo or periodo["horas"] < SECAGEM_HORAS_MINIMAS:
        frase = f"Só {periodo['horas'] if periodo else 0}h secas seguidas: não chega para secar."
    else:
        frase = "A roupa seca devagar: pouco sol direto e ar húmido."
    if indice_melhor is not None:
        frase += f" Melhor dia: {dias[indice_melhor]['nome_dia']}."
    return f"✗ Melhor não estender · {nota}", frase


def interpretar_open_meteo(resposta_open_meteo, resposta_secagem=None):
    blocos_por_data = blocos_4h_por_dia(resposta_open_meteo)
    # a secagem usa o modelo automático do Open-Meteo (o mesmo da app Seca Roupa);
    # se esse pedido falhar, usa a resposta principal (GFS)
    secagem_por_data = periodo_secagem_por_dia(resposta_secagem or resposta_open_meteo)
    nevoeiro_por_data = horas_de_nevoeiro_por_dia(resposta_secagem or resposta_open_meteo)
    motivos_por_data = motivos_por_dia(resposta_secagem or resposta_open_meteo)
    previsao_diaria = resposta_open_meteo["daily"]
    datas = previsao_diaria["time"]

    def valor_diario(variavel, posicao):
        valores = previsao_diaria.get(variavel) or []
        return valores[posicao] if posicao < len(valores) else None

    dias_previstos = []
    for posicao, data_iso in enumerate(datas):
        descricao, icone = CODIGOS_WMO.get(valor_diario("weather_code", posicao), ("—", "nublado"))
        direcao_graus = valor_diario("wind_direction_10m_dominant", posicao)
        dias_previstos.append({
            "data_iso": data_iso[:10],
            "nome_dia": nome_do_dia(data_iso),
            "descricao": descricao,
            "icone": icone,
            "temp_min": valor_diario("temperature_2m_min", posicao),
            "temp_max": valor_diario("temperature_2m_max", posicao),
            "prob_chuva": valor_diario("precipitation_probability_max", posicao),
            "vento_nos": valor_diario("wind_speed_10m_max", posicao),
            "rajada_nos": valor_diario("wind_gusts_10m_max", posicao),
            "direcao_graus": direcao_graus,
            "direcao": rumo_do_vento(direcao_graus),
            "blocos_4h": blocos_por_data.get(data_iso[:10], []),
            "secagem": secagem_por_data.get(data_iso[:10]),
            "nevoeiro_horas": nevoeiro_por_data.get(data_iso[:10], []),
            "motivos": motivos_por_data.get(data_iso[:10]),
        })
    return dias_previstos


def obter_open_meteo(config):
    parametros = {
        "latitude": config["latitude"],
        "longitude": config["longitude"],
        "daily": ",".join([
            "weather_code", "temperature_2m_max", "temperature_2m_min",
            "precipitation_probability_max", "wind_speed_10m_max",
            "wind_gusts_10m_max", "wind_direction_10m_dominant",
        ]),
        "hourly": ",".join([
            "weather_code", "temperature_2m", "precipitation_probability", "precipitation",
            "wind_speed_10m", "wind_gusts_10m", "is_day",
            "relative_humidity_2m", "direct_radiation", "diffuse_radiation",
        ]),
        "timezone": "Europe/Lisbon",
        "forecast_days": 5,
        "wind_speed_unit": "kn",
        "models": config["modelo_vento"],
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(parametros)
    resposta_principal = pedir_json(url)
    parametros_secagem = {
        "latitude": config["latitude"],
        "longitude": config["longitude"],
        "hourly": ",".join([
            "weather_code", "temperature_2m", "precipitation_probability", "precipitation", "wind_speed_10m",
            "sunshine_duration",
            "is_day", "relative_humidity_2m", "direct_radiation", "diffuse_radiation",
        ]),
        "timezone": "Europe/Lisbon",
        "forecast_days": 5,
        "wind_speed_unit": "kn",
    }
    try:
        resposta_secagem = pedir_json("https://api.open-meteo.com/v1/forecast?"
                                      + urllib.parse.urlencode(parametros_secagem))
    except Exception as erro:
        registar(f"[previsão] secagem: pedido ao modelo automático falhou ({erro}); uso o GFS")
        resposta_secagem = None
    return interpretar_open_meteo(resposta_principal, resposta_secagem)

# ---------------------------------------------------------------- AccuWeather

URL_ACCUWEATHER = "https://dataservice.accuweather.com"


def pedir_accuweather(caminho, parametros, chave_api):
    """Tenta a chave como parâmetro; se der 401, tenta como 'Bearer' (contas novas)."""
    try:
        parametros_com_chave = dict(parametros, apikey=chave_api)
        return pedir_json(f"{URL_ACCUWEATHER}{caminho}?{urllib.parse.urlencode(parametros_com_chave)}")
    except urllib.error.HTTPError as erro_http:
        if erro_http.code != 401:
            raise
        return pedir_json(f"{URL_ACCUWEATHER}{caminho}?{urllib.parse.urlencode(parametros)}",
                          {"Authorization": f"Bearer {chave_api}"})


def interpretar_accuweather(resposta_accuweather):
    dias_previstos = []
    for previsao_do_dia in resposta_accuweather["DailyForecasts"]:
        periodo_diurno = previsao_do_dia.get("Day", {})
        dias_previstos.append({
            "data_iso": previsao_do_dia["Date"][:10],
            "nome_dia": nome_do_dia(previsao_do_dia["Date"]),
            "descricao": periodo_diurno.get("IconPhrase", "—"),
            "icone": icone_accuweather(periodo_diurno.get("Icon")),
            "temp_min": previsao_do_dia["Temperature"]["Minimum"]["Value"],
            "temp_max": previsao_do_dia["Temperature"]["Maximum"]["Value"],
            "prob_chuva": periodo_diurno.get("PrecipitationProbability"),
        })
    return dias_previstos


def obter_accuweather(config):
    chave_api = (config.get("accuweather_api_key") or "").strip()
    if not chave_api:
        raise ValueError("falta a chave AccuWeather no config.json")
    if not config.get("accuweather_location_key"):
        localidade = pedir_accuweather(
            "/locations/v1/cities/geoposition/search",
            {"q": f"{config['latitude']},{config['longitude']}", "language": "pt-pt"}, chave_api)
        config["accuweather_location_key"] = localidade["Key"]
        gravar_json(CAMINHO_CONFIG, config)
    resposta = pedir_accuweather(f"/forecasts/v1/daily/5day/{config['accuweather_location_key']}",
                                 {"language": "pt-pt", "metric": "true", "details": "true"},
                                 chave_api)
    return interpretar_accuweather(resposta)

# ---------------------------------------------------------------- avisos do IPMA

URL_AVISOS_IPMA = "https://api.ipma.pt/open-data/forecast/warnings/warnings_www.json"
GRAVIDADE_AVISO = {"yellow": 1, "orange": 2, "red": 3}
NOME_NIVEL_AVISO = {"yellow": "amarelo", "orange": "laranja", "red": "vermelho"}


def obter_avisos_ipma(config):
    """Avisos meteorológicos ativos (amarelo, laranja, vermelho) da zona configurada."""
    avisos = []
    for aviso in pedir_json(URL_AVISOS_IPMA):
        nivel = aviso.get("awarenessLevelID")
        if aviso.get("idAreaAviso") != config["area_aviso_ipma"] or nivel not in GRAVIDADE_AVISO:
            continue
        avisos.append({"nivel": nivel, "tipo": aviso.get("awarenessTypeName", "—"),
                       "inicio": aviso.get("startTime"), "fim": aviso.get("endTime"),
                       "texto": (aviso.get("text") or "").strip()})
    return avisos


def avisos_do_dia(avisos, data_iso):
    """Avisos que tocam o dia (das 00h às 24h), do mais grave para o menos grave."""
    if not data_iso:
        return []
    inicio_do_dia = datetime.datetime.fromisoformat(data_iso)
    fim_do_dia = inicio_do_dia + datetime.timedelta(days=1)
    avisos_no_dia = []
    for aviso in avisos or []:
        try:
            inicio = datetime.datetime.fromisoformat(aviso["inicio"])
            fim = datetime.datetime.fromisoformat(aviso["fim"])
        except (TypeError, ValueError, KeyError):
            continue
        if inicio < fim_do_dia and fim > inicio_do_dia:
            avisos_no_dia.append(aviso)
    return sorted(avisos_no_dia, key=lambda aviso: -GRAVIDADE_AVISO[aviso["nivel"]])


def texto_dos_avisos(avisos_no_dia, data_iso):
    linhas = []
    for aviso in avisos_no_dia:
        inicio = datetime.datetime.fromisoformat(aviso["inicio"])
        fim = datetime.datetime.fromisoformat(aviso["fim"])
        hora_inicio = f"{inicio:%H}h" if inicio.date().isoformat() == data_iso else "00h"
        hora_fim = f"{fim:%H}h" if fim.date().isoformat() == data_iso else "24h"
        linha = f"⚠ Aviso {NOME_NIVEL_AVISO[aviso['nivel']]}: {aviso['tipo'].lower()}, {hora_inicio}–{hora_fim}"
        if aviso.get("texto"):
            linha += f"\n   {aviso['texto']}"
        linhas.append(linha)
    return "\n".join(linhas) + "\n(fonte: IPMA)"

# ---------------------------------------------------------------- observação real (METAR)

def interpretar_metar(resposta_metar):
    """Última observação METAR do aeroporto (JSON da aviationweather.gov)."""
    if not resposta_metar:
        raise ValueError("sem observação recente")
    ultima_observacao = resposta_metar[0]
    direcao_vento = ultima_observacao.get("wdir")
    if direcao_vento == "VRB":
        direcao_texto = "variável"
    else:
        direcao_texto = rumo_do_vento(direcao_vento if isinstance(direcao_vento, (int, float))
                                      else None)
    return {
        "temperatura": ultima_observacao.get("temp"),
        "vento_nos": ultima_observacao.get("wspd"),
        "rajada_nos": ultima_observacao.get("wgst"),
        "direcao": direcao_texto,
        "medido_em": ultima_observacao.get("obsTime"),  # segundos desde 1970 (UTC)
    }


def obter_metar(config):
    if not config.get("estacao_metar"):
        return None   # nenhum aeroporto perto desta localidade
    parametros = urllib.parse.urlencode({"ids": config["estacao_metar"], "format": "json"})
    return interpretar_metar(pedir_json(f"https://aviationweather.gov/api/data/metar?{parametros}"))



# ---------------------------------------------------------------- escolha da localidade
# Os 308 concelhos (distrito, concelho, latitude, longitude), iguais aos da app web,
# para escolher a localidade mesmo sem internet.
CONCELHOS_PORTUGAL = [
    ('Açores', 'Angra do Heroísmo', 38.7206, -27.2228),
    ('Açores', 'Calheta de São Jorge', 38.5999, -27.9083),
    ('Açores', 'Corvo', 39.6977, -31.1055),
    ('Açores', 'Horta', 38.5796, -28.7164),
    ('Açores', 'Lagoa (açores)', 37.7429, -25.545),
    ('Açores', 'Lajes das Flores', 39.4303, -31.2077),
    ('Açores', 'Lajes do Pico', 38.4299, -28.2142),
    ('Açores', 'Madalena', 38.4865, -28.4528),
    ('Açores', 'Nordeste', 37.8182, -25.2214),
    ('Açores', 'Ponta Delgada', 37.8216, -25.7208),
    ('Açores', 'Povoação', 37.7671, -25.2567),
    ('Açores', 'Praia da Vitória', 38.7393, -27.1599),
    ('Açores', 'Ribeira Grande', 37.8137, -25.4556),
    ('Açores', 'Santa Cruz da Graciosa', 39.0529, -28.0102),
    ('Açores', 'Santa Cruz das Flores', 39.4745, -31.1906),
    ('Açores', 'São Roque do Pico', 38.4972, -28.283),
    ('Açores', 'Velas', 38.6912, -28.1667),
    ('Açores', 'Vila do Porto', 36.9726, -25.0994),
    ('Açores', 'Vila Franca do Campo', 37.7448, -25.4156),
    ('Aveiro', 'Águeda', 40.5951, -8.4018),
    ('Aveiro', 'Albergaria-a-Velha', 40.6945, -8.5202),
    ('Aveiro', 'Anadia', 40.4539, -8.4457),
    ('Aveiro', 'Arouca', 40.9305, -8.2617),
    ('Aveiro', 'Aveiro', 40.628, -8.6423),
    ('Aveiro', 'Castelo de Paiva', 41.0212, -8.3154),
    ('Aveiro', 'Espinho', 40.9953, -8.6234),
    ('Aveiro', 'Estarreja', 40.7612, -8.5893),
    ('Aveiro', 'Ílhavo', 40.6112, -8.6921),
    ('Aveiro', 'Mealhada', 40.3476, -8.4419),
    ('Aveiro', 'Murtosa', 40.7609, -8.6643),
    ('Aveiro', 'Oliveira de Azeméis', 40.8481, -8.468),
    ('Aveiro', 'Oliveira do Bairro', 40.5147, -8.545),
    ('Aveiro', 'Ovar', 40.886, -8.6096),
    ('Aveiro', 'Santa Maria da Feira', 40.9628, -8.5009),
    ('Aveiro', 'São João da Madeira', 40.8977, -8.4928),
    ('Aveiro', 'Sever do Vouga', 40.7183, -8.3442),
    ('Aveiro', 'Vagos', 40.5035, -8.6959),
    ('Aveiro', 'Vale de Cambra', 40.8334, -8.3358),
    ('Beja', 'Aljustrel', 37.8902, -8.1922),
    ('Beja', 'Almodôvar', 37.4751, -8.0812),
    ('Beja', 'Alvito', 38.24, -8.0455),
    ('Beja', 'Barrancos', 38.1546, -7.0712),
    ('Beja', 'Beja', 37.9695, -7.8579),
    ('Beja', 'Castro Verde', 37.6943, -8.0478),
    ('Beja', 'Cuba', 38.2056, -7.9201),
    ('Beja', 'Ferreira do Alentejo', 38.0944, -8.1934),
    ('Beja', 'Mértola', 37.6407, -7.6803),
    ('Beja', 'Moura', 38.1459, -7.2598),
    ('Beja', 'Odemira', 37.6223, -8.5657),
    ('Beja', 'Ourique', 37.636, -8.3013),
    ('Beja', 'Serpa', 37.9588, -7.4653),
    ('Beja', 'Vidigueira', 38.1611, -7.6839),
    ('Braga', 'Amares', 41.6517, -8.3379),
    ('Braga', 'Barcelos', 41.5342, -8.6202),
    ('Braga', 'Braga', 41.5405, -8.4108),
    ('Braga', 'Cabeceiras de Basto', 41.5317, -7.9398),
    ('Braga', 'Celorico de Basto', 41.4034, -8.0418),
    ('Braga', 'Esposende', 41.5455, -8.7561),
    ('Braga', 'Fafe', 41.4694, -8.1516),
    ('Braga', 'Guimarães', 41.4656, -8.312),
    ('Braga', 'Póvoa de Lanhoso', 41.5872, -8.2456),
    ('Braga', 'Terras de Bouro', 41.7351, -8.2038),
    ('Braga', 'Vieira do Minho', 41.6236, -8.1205),
    ('Braga', 'Vila Nova de Famalicão', 41.4087, -8.5001),
    ('Braga', 'Vila Verde', 41.6698, -8.4268),
    ('Braga', 'Vizela', 41.3734, -8.2871),
    ('Bragança', 'Alfândega da Fé', 41.3556, -6.945),
    ('Bragança', 'Bragança', 41.7636, -6.735),
    ('Bragança', 'Carrazeda de Ansiães', 41.237, -7.3092),
    ('Bragança', 'Freixo de Espada à Cinta', 41.1366, -6.8417),
    ('Bragança', 'Macedo de Cavaleiros', 41.5575, -6.8941),
    ('Bragança', 'Miranda do Douro', 41.51, -6.3608),
    ('Bragança', 'Mirandela', 41.5345, -7.198),
    ('Bragança', 'Mogadouro', 41.3304, -6.6695),
    ('Bragança', 'Torre de Moncorvo', 41.1711, -7.0109),
    ('Bragança', 'Vila Flor', 41.3203, -7.1654),
    ('Bragança', 'Vimioso', 41.5695, -6.5224),
    ('Bragança', 'Vinhais', 41.831, -7.0373),
    ('Castelo Branco', 'Belmonte', 40.3303, -7.3315),
    ('Castelo Branco', 'Castelo Branco', 39.8623, -7.5149),
    ('Castelo Branco', 'Covilhã', 40.2659, -7.5764),
    ('Castelo Branco', 'Fundão', 40.125, -7.5346),
    ('Castelo Branco', 'Idanha-a-Nova', 39.8769, -7.1128),
    ('Castelo Branco', 'Oleiros', 39.9349, -7.8897),
    ('Castelo Branco', 'Penamacor', 40.1869, -7.1257),
    ('Castelo Branco', 'Proença-a-Nova', 39.7182, -7.8877),
    ('Castelo Branco', 'Sertã', 39.8378, -8.1045),
    ('Castelo Branco', 'Vila de Rei', 39.6856, -8.1441),
    ('Castelo Branco', 'Vila Velha de Ródão', 39.6663, -7.6584),
    ('Coimbra', 'Arganil', 40.2202, -7.9949),
    ('Coimbra', 'Cantanhede', 40.3654, -8.6637),
    ('Coimbra', 'Coimbra', 40.2255, -8.4523),
    ('Coimbra', 'Condeixa-a-Nova', 40.1042, -8.4948),
    ('Coimbra', 'Figueira da Foz', 40.1697, -8.8046),
    ('Coimbra', 'Góis', 40.0866, -8.0645),
    ('Coimbra', 'Lousã', 40.1288, -8.2315),
    ('Coimbra', 'Mira', 40.4457, -8.7538),
    ('Coimbra', 'Miranda do Corvo', 40.1102, -8.3239),
    ('Coimbra', 'Montemor-o-Velho', 40.2116, -8.6613),
    ('Coimbra', 'Oliveira do Hospital', 40.379, -7.87),
    ('Coimbra', 'Pampilhosa da Serra', 40.0719, -7.9322),
    ('Coimbra', 'Penacova', 40.2947, -8.249),
    ('Coimbra', 'Penela', 40.0045, -8.3724),
    ('Coimbra', 'Soure', 40.0624, -8.5943),
    ('Coimbra', 'Tábua', 40.3323, -8.0165),
    ('Coimbra', 'Vila Nova de Poiares', 40.2154, -8.252),
    ('Évora', 'Alandroal', 38.6021, -7.3837),
    ('Évora', 'Arraiolos', 38.7781, -7.9135),
    ('Évora', 'Borba', 38.8199, -7.4779),
    ('Évora', 'Estremoz', 38.8466, -7.6263),
    ('Évora', 'Évora', 38.5544, -7.8603),
    ('Évora', 'Montemor-o-Novo', 38.653, -8.3059),
    ('Évora', 'Mora', 38.916, -8.081),
    ('Évora', 'Mourão', 38.2975, -7.2687),
    ('Évora', 'Portel', 38.3135, -7.6968),
    ('Évora', 'Redondo', 38.6153, -7.6074),
    ('Évora', 'Reguengos de Monsaraz', 38.377, -7.4754),
    ('Évora', 'Vendas Novas', 38.6484, -8.5183),
    ('Évora', 'Viana do Alentejo', 38.3906, -8.1156),
    ('Évora', 'Vila Viçosa', 38.7596, -7.3537),
    ('Faro', 'Albufeira', 37.1444, -8.2283),
    ('Faro', 'Alcoutim', 37.4023, -7.667),
    ('Faro', 'Aljezur', 37.2962, -8.7964),
    ('Faro', 'Castro Marim', 37.2809, -7.5248),
    ('Faro', 'Faro', 37.0538, -7.9079),
    ('Faro', 'Lagoa', 37.1326, -8.4509),
    ('Faro', 'Lagos', 37.1531, -8.7362),
    ('Faro', 'Loulé', 37.2143, -8.0551),
    ('Faro', 'Monchique', 37.3109, -8.5876),
    ('Faro', 'Olhão', 37.0646, -7.8066),
    ('Faro', 'Portimão', 37.1942, -8.5849),
    ('Faro', 'São Brás de Alportel', 37.1956, -7.8755),
    ('Faro', 'Silves', 37.264, -8.3562),
    ('Faro', 'Tavira', 37.2205, -7.742),
    ('Faro', 'Vila do Bispo', 37.0795, -8.8849),
    ('Faro', 'Vila Real de Santo António', 37.2007, -7.484),
    ('Guarda', 'Aguiar da Beira', 40.7818, -7.5251),
    ('Guarda', 'Almeida', 40.63, -6.9229),
    ('Guarda', 'Celorico da Beira', 40.6122, -7.3833),
    ('Guarda', 'Figueira de Castelo Rodrigo', 40.8925, -6.9612),
    ('Guarda', 'Fornos de Algodres', 40.6578, -7.5046),
    ('Guarda', 'Gouveia', 40.4978, -7.5882),
    ('Guarda', 'Guarda', 40.5408, -7.25),
    ('Guarda', 'Manteigas', 40.3864, -7.5159),
    ('Guarda', 'Mêda', 40.9303, -7.2567),
    ('Guarda', 'Pinhel', 40.7794, -7.1081),
    ('Guarda', 'Sabugal', 40.4034, -7.0568),
    ('Guarda', 'Seia', 40.3827, -7.7163),
    ('Guarda', 'Trancoso', 40.8056, -7.3267),
    ('Guarda', 'Vila Nova de Foz Côa', 41.0511, -7.1612),
    ('Leiria', 'Alcobaça', 39.5631, -9.0077),
    ('Leiria', 'Alvaiázere', 39.816, -8.3925),
    ('Leiria', 'Ansião', 39.9411, -8.4368),
    ('Leiria', 'Batalha', 39.6232, -8.7725),
    ('Leiria', 'Bombarral', 39.2749, -9.1619),
    ('Leiria', 'Caldas da Rainha', 39.4006, -9.1091),
    ('Leiria', 'Castanheira de Pêra', 40.0178, -8.192),
    ('Leiria', 'Figueiró dos Vinhos', 39.9303, -8.2869),
    ('Leiria', 'Leiria', 39.8011, -8.7957),
    ('Leiria', 'Marinha Grande', 39.7896, -8.9541),
    ('Leiria', 'Nazaré', 39.5806, -9.0432),
    ('Leiria', 'Óbidos', 39.3681, -9.1753),
    ('Leiria', 'Pedrógão Grande', 39.9434, -8.1847),
    ('Leiria', 'Peniche', 39.3523, -9.3867),
    ('Leiria', 'Pombal', 39.9112, -8.7011),
    ('Leiria', 'Porto de Mós', 39.5584, -8.8105),
    ('Lisboa', 'Alenquer', 39.0947, -9.0413),
    ('Lisboa', 'Amadora', 38.7595, -9.2316),
    ('Lisboa', 'Arruda dos Vinhos', 38.9751, -9.1002),
    ('Lisboa', 'Azambuja', 39.1308, -8.8933),
    ('Lisboa', 'Cadaval', 39.2398, -9.0768),
    ('Lisboa', 'Cascais', 38.7224, -9.3973),
    ('Lisboa', 'Lisboa', 38.7384, -9.1621),
    ('Lisboa', 'Loures', 38.8579, -9.1574),
    ('Lisboa', 'Lourinhã', 39.2461, -9.2637),
    ('Lisboa', 'Mafra', 38.9636, -9.2936),
    ('Lisboa', 'Odivelas', 38.7954, -9.1955),
    ('Lisboa', 'Oeiras', 38.7126, -9.2704),
    ('Lisboa', 'Sintra', 38.8355, -9.3606),
    ('Lisboa', 'Sobral de Monte Agraço', 38.9919, -9.1696),
    ('Lisboa', 'Torres Vedras', 39.1101, -9.2739),
    ('Lisboa', 'Vila Franca de Xira', 38.9124, -8.98),
    ('Madeira', 'Calheta', 32.7716, -17.1707),
    ('Madeira', 'Câmara de Lobos', 32.7033, -16.9797),
    ('Madeira', 'Funchal', 31.3822, -16.4117),
    ('Madeira', 'Machico', 32.744, -16.7804),
    ('Madeira', 'Ponta do Sol', 32.7242, -17.0938),
    ('Madeira', 'Porto Moniz', 32.8189, -17.148),
    ('Madeira', 'Porto Santo', 33.0621, -16.3441),
    ('Madeira', 'Ribeira Brava', 32.7051, -17.035),
    ('Madeira', 'Santa Cruz', 32.5693, -16.6795),
    ('Madeira', 'Santana', 32.7777, -16.9056),
    ('Madeira', 'São Vicente', 32.7884, -17.0151),
    ('Portalegre', 'Alter do Chão', 39.2235, -7.7002),
    ('Portalegre', 'Arronches', 39.1071, -7.2502),
    ('Portalegre', 'Avis', 39.0797, -7.9243),
    ('Portalegre', 'Campo Maior', 39.0121, -7.0502),
    ('Portalegre', 'Castelo de Vide', 39.4759, -7.4884),
    ('Portalegre', 'Crato', 39.3081, -7.6842),
    ('Portalegre', 'Elvas', 38.9043, -7.2286),
    ('Portalegre', 'Fronteira', 39.0789, -7.6423),
    ('Portalegre', 'Gavião', 39.4496, -7.8772),
    ('Portalegre', 'Marvão', 39.4041, -7.3636),
    ('Portalegre', 'Monforte', 39.0278, -7.433),
    ('Portalegre', 'Nisa', 39.5205, -7.6817),
    ('Portalegre', 'Ponte de Sor', 39.1814, -8.0841),
    ('Portalegre', 'Portalegre', 39.2725, -7.395),
    ('Portalegre', 'Sousel', 38.9591, -7.7272),
    ('Porto', 'Amarante', 41.2823, -8.0552),
    ('Porto', 'Baião', 41.1693, -7.9955),
    ('Porto', 'Felgueiras', 41.3529, -8.1949),
    ('Porto', 'Gondomar', 41.1024, -8.4783),
    ('Porto', 'Lousada', 41.291, -8.2656),
    ('Porto', 'Maia', 41.2375, -8.6046),
    ('Porto', 'Marco de Canaveses', 41.1616, -8.1671),
    ('Porto', 'Matosinhos', 41.2223, -8.6623),
    ('Porto', 'Paços de Ferreira', 41.2898, -8.3849),
    ('Porto', 'Paredes', 41.164, -8.3851),
    ('Porto', 'Penafiel', 41.1441, -8.2808),
    ('Porto', 'Porto', 41.1621, -8.622),
    ('Porto', 'Póvoa de Varzim', 41.4183, -8.6898),
    ('Porto', 'Santo Tirso', 41.3112, -8.4182),
    ('Porto', 'Trofa', 41.3025, -8.5703),
    ('Porto', 'Valongo', 41.2049, -8.5054),
    ('Porto', 'Vila do Conde', 41.3406, -8.6893),
    ('Porto', 'Vila Nova de Gaia', 41.0784, -8.5622),
    ('Santarém', 'Abrantes', 39.4399, -8.1475),
    ('Santarém', 'Alcanena', 39.4806, -8.6904),
    ('Santarém', 'Almeirim', 39.168, -8.5754),
    ('Santarém', 'Alpiarça', 39.2388, -8.5634),
    ('Santarém', 'Benavente', 38.8817, -8.8106),
    ('Santarém', 'Cartaxo', 39.135, -8.798),
    ('Santarém', 'Chamusca', 39.2675, -8.3766),
    ('Santarém', 'Constância', 39.4222, -8.2927),
    ('Santarém', 'Coruche', 38.9364, -8.4269),
    ('Santarém', 'Entroncamento', 39.466, -8.4776),
    ('Santarém', 'Ferreira do Zêzere', 39.7239, -8.329),
    ('Santarém', 'Golegã', 39.3881, -8.5129),
    ('Santarém', 'Mação', 39.6086, -7.9586),
    ('Santarém', 'Ourém', 39.6873, -8.5627),
    ('Santarém', 'Rio Maior', 39.3505, -8.8923),
    ('Santarém', 'Salvaterra de Magos', 39.0472, -8.6952),
    ('Santarém', 'Santarém', 39.3259, -8.7282),
    ('Santarém', 'Sardoal', 39.562, -8.1381),
    ('Santarém', 'Tomar', 39.5922, -8.3745),
    ('Santarém', 'Torres Novas', 39.5146, -8.562),
    ('Santarém', 'Vila Nova da Barquinha', 39.484, -8.3974),
    ('Setúbal', 'Alcácer do Sal', 38.3657, -8.4762),
    ('Setúbal', 'Alcochete', 38.7488, -8.9207),
    ('Setúbal', 'Almada', 38.6194, -9.1957),
    ('Setúbal', 'Barreiro', 38.634, -9.046),
    ('Setúbal', 'Grândola', 38.2644, -8.5755),
    ('Setúbal', 'Moita', 38.649, -8.9977),
    ('Setúbal', 'Montijo', 38.7451, -8.7704),
    ('Setúbal', 'Palmela', 38.6269, -8.8192),
    ('Setúbal', 'Santiago do Cacém', 37.9382, -8.5594),
    ('Setúbal', 'Seixal', 38.5983, -9.1131),
    ('Setúbal', 'Sesimbra', 38.4962, -9.1203),
    ('Setúbal', 'Setúbal', 38.5173, -8.8935),
    ('Setúbal', 'Sines', 37.9271, -8.786),
    ('Viana do Castelo', 'Arcos de Valdevez', 41.9047, -8.3614),
    ('Viana do Castelo', 'Caminha', 41.8491, -8.7735),
    ('Viana do Castelo', 'Melgaço', 42.039, -8.2126),
    ('Viana do Castelo', 'Monção', 42.0281, -8.4182),
    ('Viana do Castelo', 'Paredes de Coura', 41.9134, -8.582),
    ('Viana do Castelo', 'Ponte da Barca', 41.8057, -8.3208),
    ('Viana do Castelo', 'Ponte de Lima', 41.747, -8.5806),
    ('Viana do Castelo', 'Valença', 41.992, -8.6056),
    ('Viana do Castelo', 'Viana do Castelo', 41.718, -8.7616),
    ('Viana do Castelo', 'Vila Nova de Cerveira', 41.9187, -8.7117),
    ('Vila Real', 'Alijó', 41.2916, -7.4829),
    ('Vila Real', 'Boticas', 41.6869, -7.7403),
    ('Vila Real', 'Chaves', 41.7306, -7.4067),
    ('Vila Real', 'Mesão Frio', 41.1606, -7.8674),
    ('Vila Real', 'Mondim de Basto', 41.3972, -7.8849),
    ('Vila Real', 'Montalegre', 41.757, -7.8495),
    ('Vila Real', 'Murça', 41.4259, -7.4515),
    ('Vila Real', 'Peso da Régua', 41.1918, -7.7711),
    ('Vila Real', 'Ribeira de Pena', 41.528, -7.807),
    ('Vila Real', 'Sabrosa', 41.2843, -7.5948),
    ('Vila Real', 'Santa Marta de Penaguião', 41.2233, -7.8197),
    ('Vila Real', 'Valpaços', 41.612, -7.3509),
    ('Vila Real', 'Vila Pouca de Aguiar', 41.5154, -7.628),
    ('Vila Real', 'Vila Real', 41.3006, -7.7608),
    ('Viseu', 'Armamar', 41.091, -7.6869),
    ('Viseu', 'Carregal do Sal', 40.4593, -7.9858),
    ('Viseu', 'Castro Daire', 40.9067, -7.9413),
    ('Viseu', 'Cinfães', 41.0328, -8.107),
    ('Viseu', 'Lamego', 41.0717, -7.8228),
    ('Viseu', 'Mangualde', 40.5887, -7.7293),
    ('Viseu', 'Moimenta da Beira', 40.9563, -7.6442),
    ('Viseu', 'Mortágua', 40.4198, -8.2585),
    ('Viseu', 'Nelas', 40.5224, -7.846),
    ('Viseu', 'Oliveira de Frades', 40.6838, -8.2316),
    ('Viseu', 'Penalva do Castelo', 40.6753, -7.6596),
    ('Viseu', 'Penedono', 40.9873, -7.3934),
    ('Viseu', 'Resende', 41.0749, -7.939),
    ('Viseu', 'Santa Comba Dão', 40.3993, -8.1159),
    ('Viseu', 'São João da Pesqueira', 41.107, -7.4302),
    ('Viseu', 'São Pedro do Sul', 40.8329, -8.0913),
    ('Viseu', 'Sátão', 40.7779, -7.6731),
    ('Viseu', 'Sernancelhe', 40.9172, -7.5174),
    ('Viseu', 'Tabuaço', 41.0899, -7.5575),
    ('Viseu', 'Tarouca', 41.0176, -7.7552),
    ('Viseu', 'Tondela', 40.5443, -8.1338),
    ('Viseu', 'Vila Nova de Paiva', 40.8564, -7.7778),
    ('Viseu', 'Viseu', 40.6892, -7.9253),
    ('Viseu', 'Vouzela', 40.6754, -8.1408),
]

# Zona de avisos do IPMA de cada distrito (as ilhas ainda não têm).
ZONA_AVISO_IPMA_POR_DISTRITO = {
    "Aveiro": "AVR", "Beja": "BJA", "Braga": "BRG", "Bragança": "BGC", "Castelo Branco": "CBO",
    "Coimbra": "CBR", "Évora": "EVR", "Faro": "FAR", "Guarda": "GDA", "Leiria": "LRA",
    "Lisboa": "LSB", "Portalegre": "PTG", "Porto": "PTO", "Santarém": "STM", "Setúbal": "STB",
    "Viana do Castelo": "VCT", "Vila Real": "VRL", "Viseu": "VIS",
}

# Aeroportos com observações (METAR) para a medição "Agora"
ESTACOES_METAR = [
    ("LPPT", 38.774, -9.134), ("LPPR", 41.248, -8.681), ("LPFR", 37.014, -7.966),
    ("LPBJ", 38.079, -7.932), ("LPMA", 32.698, -16.774), ("LPPS", 33.073, -16.350),
    ("LPPD", 37.741, -25.698), ("LPLA", 38.762, -27.091), ("LPHR", 38.520, -28.716),
]
DISTANCIA_MAXIMA_AEROPORTO_KM = 40


def distancia_km(latitude_a, longitude_a, latitude_b, longitude_b):
    """Distância em linha reta entre dois pontos (fórmula de haversine)."""
    raio_terra_km = 6371.0
    diferenca_latitude = math.radians(latitude_b - latitude_a)
    diferenca_longitude = math.radians(longitude_b - longitude_a)
    parcela = (math.sin(diferenca_latitude / 2) ** 2 + math.cos(math.radians(latitude_a))
               * math.cos(math.radians(latitude_b)) * math.sin(diferenca_longitude / 2) ** 2)
    return 2 * raio_terra_km * math.asin(math.sqrt(parcela))


def estacao_metar_mais_proxima(latitude, longitude):
    """Código do aeroporto mais próximo, ou "" se nenhum estiver a menos de 40 km."""
    codigo, distancia = min(((codigo_estacao, distancia_km(latitude, longitude, latitude_estacao, longitude_estacao))
                             for codigo_estacao, latitude_estacao, longitude_estacao in ESTACOES_METAR),
                            key=lambda estacao: estacao[1])
    return codigo if distancia <= DISTANCIA_MAXIMA_AEROPORTO_KM else ""


def lista_de_distritos():
    nomes = sorted({distrito for distrito, _, _, _ in CONCELHOS_PORTUGAL}, key=sem_acentos)
    ilhas = [nome for nome in ("Madeira", "Açores") if nome in nomes]
    return [nome for nome in nomes if nome not in ilhas] + ilhas


def sem_acentos(texto):
    import unicodedata
    return "".join(caracter for caracter in unicodedata.normalize("NFD", texto)
                   if unicodedata.category(caracter) != "Mn").lower()


def procurar_localidades(texto, distrito=None):
    """Localidades com este nome (Open-Meteo Geocoding), num distrito ou em todo o país."""
    parametros = urllib.parse.urlencode({"name": texto, "count": 30, "language": "pt",
                                         "countryCode": "PT", "format": "json"})
    resposta = pedir_json(f"https://geocoding-api.open-meteo.com/v1/search?{parametros}")
    distritos_conhecidos = lista_de_distritos()
    localidades = []
    for resultado in resposta.get("results") or []:
        regiao = (resultado.get("admin1") or "").replace("Distrito de ", "")
        distrito_encontrado = next((nome for nome in distritos_conhecidos
                                    if sem_acentos(nome) == sem_acentos(regiao)), None)
        if distrito_encontrado is None or (distrito and distrito_encontrado != distrito):
            continue
        partes_descricao = []
        for parte in (resultado.get("admin3"), resultado.get("admin2"), None if distrito else distrito_encontrado):
            if parte and parte not in partes_descricao:
                partes_descricao.append(parte)
        localidades.append({"nome": resultado["name"], "distrito": distrito_encontrado,
                            "descricao": " · ".join(partes_descricao),
                            "latitude": resultado["latitude"], "longitude": resultado["longitude"]})
    return localidades


def configurar_local(config, nome, distrito, latitude, longitude):
    """Muda a localidade e ajusta os avisos do IPMA e o aeroporto a essa zona."""
    config.update({
        "nome_local": nome, "distrito": distrito,
        "latitude": round(latitude, 4), "longitude": round(longitude, 4),
        "area_aviso_ipma": ZONA_AVISO_IPMA_POR_DISTRITO.get(distrito, ""),
        "estacao_metar": estacao_metar_mais_proxima(latitude, longitude),
        "accuweather_location_key": "",   # a chave AccuWeather era da localidade anterior
    })


def juntar_fontes(dias_accuweather, dias_open_meteo):
    """Uma linha por dia: tempo/temperaturas do AccuWeather (se houver) e vento/detalhe
    da Open-Meteo."""
    open_meteo_por_data = {dia.get("data_iso"): dia for dia in dias_open_meteo}
    dias_base = dias_accuweather or dias_open_meteo
    dias_juntos = []
    for dia_base in dias_base:
        dia_open_meteo = open_meteo_por_data.get(dia_base.get("data_iso"), {})
        dias_juntos.append({
            "data_iso": dia_base.get("data_iso"),
            "nome_dia": dia_base.get("nome_dia", "—"),
            "descricao": dia_base.get("descricao", "—"),
            "icone": dia_base.get("icone", "nublado"),
            "temp_min": dia_base.get("temp_min"),
            "temp_max": dia_base.get("temp_max"),
            "prob_chuva": dia_base.get("prob_chuva"),
            "vento_nos": dia_open_meteo.get("vento_nos"),
            "rajada_nos": dia_open_meteo.get("rajada_nos"),
            "direcao": dia_open_meteo.get("direcao", "—"),
            "blocos_4h": dia_open_meteo.get("blocos_4h") or [],
            "secagem": dia_open_meteo.get("secagem"),
            "nevoeiro_horas": dia_open_meteo.get("nevoeiro_horas") or [],
        })
        if "motivos" in dia_open_meteo:   # previsões guardadas por versões antigas não têm
            dias_juntos[-1]["motivos"] = dia_open_meteo["motivos"]
    return dias_juntos

# ---------------------------------------------------------------- ícones
# Ícones PNG (com suavização) embutidos em base64, em vários tamanhos para diferentes
# escalas de ecrã. Os dados estão no fim do ficheiro (ICONES_PNG e GLIFOS_PNG).

# ---------------------------------------------------------------- Windows

CHAVE_REGISTO_ARRANQUE = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOME_NO_ARRANQUE = "WidgetTempo"


def comando_de_arranque():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    return f'"{pythonw}" "{os.path.abspath(__file__)}"'


def arranque_ativo():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_REGISTO_ARRANQUE) as chave_registo:
            winreg.QueryValueEx(chave_registo, NOME_NO_ARRANQUE)
        return True
    except Exception:
        return False


def definir_arranque(ativar):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_REGISTO_ARRANQUE, 0,
                        winreg.KEY_SET_VALUE) as chave_registo:
        if ativar:
            winreg.SetValueEx(chave_registo, NOME_NO_ARRANQUE, 0, winreg.REG_SZ,
                              comando_de_arranque())
        else:
            try:
                winreg.DeleteValue(chave_registo, NOME_NO_ARRANQUE)
            except FileNotFoundError:
                pass


def ja_esta_aberto(segundos_de_espera=0):
    """Evita dois widgets ao mesmo tempo (ex.: atalho de arranque + registo).
    Depois de uma atualização, espera que a versão anterior acabe de fechar."""
    try:
        import ctypes
        import time
        kernel32 = ctypes.windll.kernel32
        limite_espera = time.monotonic() + segundos_de_espera
        while True:
            identificador_mutex = kernel32.CreateMutexW(None, False, "WidgetTempo_unico")
            if kernel32.GetLastError() != 183:  # 183 = ERROR_ALREADY_EXISTS
                ja_esta_aberto.mutex = identificador_mutex
                return False
            kernel32.CloseHandle(identificador_mutex)
            if time.monotonic() >= limite_espera:
                return True
            time.sleep(0.5)
    except Exception:
        return False

# ---------------------------------------------------------------- atualização automática

def registar(mensagem):
    """Escreve uma linha no widget.log (com data e hora). Nunca deixa o widget falhar."""
    try:
        if (os.path.exists(CAMINHO_REGISTO)
                and os.path.getsize(CAMINHO_REGISTO) > TAMANHO_MAXIMO_REGISTO):
            os.replace(CAMINHO_REGISTO, CAMINHO_REGISTO_ANTERIOR)
        with open(CAMINHO_REGISTO, "a", encoding="utf-8") as registo:
            registo.write(f"{datetime.datetime.now():%d/%m/%Y %H:%M:%S}  {mensagem}\n")
    except Exception:
        pass


def registar_atualizacao(mensagem):
    registar(f"[atualização] {mensagem}")


def versao_como_numeros(texto_versao):
    return tuple(int(parte) for parte in str(texto_versao).split("."))


def descarregar_do_repositorio(url_base, nome_ficheiro, marca_tempo):
    """Descarrega um ficheiro publicado: primeiro pelo raw.githubusercontent.com e, se
    falhar (ex.: DNS), pela API do GitHub. Devolve os bytes do ficheiro."""
    try:
        pedido = urllib.request.Request(f"{url_base}{nome_ficheiro}?t={marca_tempo}",
                                        headers={"User-Agent": "WidgetTempo/1.0"})
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            return resposta.read()
    except Exception as erro_principal:
        if url_base != URL_ATUALIZACOES:
            raise  # endereço de teste: não usa o caminho alternativo
        registar_atualizacao(f"{nome_ficheiro}: caminho principal falhou ({erro_principal}); "
                             "a tentar pela API do GitHub")
        pedido = urllib.request.Request(
            f"{URL_ATUALIZACOES_ALTERNATIVO}{nome_ficheiro}?ref=main",
            headers={"User-Agent": "WidgetTempo/1.0", "Accept": "application/vnd.github.raw"})
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            return resposta.read()


def procurar_e_instalar_atualizacao(url_base=None):
    """Se houver versão mais recente publicada, descarrega-a, valida-a e substitui
    este ficheiro (guardando o anterior). Devolve True se instalou uma versão nova.
    Nunca substitui nada se alguma verificação falhar."""
    import hashlib
    if getattr(sys, "frozen", False):
        return False  # o .exe não se atualiza a si próprio; usar o .pyw
    url_base = url_base or URL_ATUALIZACOES
    marca_tempo = int(datetime.datetime.now().timestamp())
    try:
        manifesto = json.loads(descarregar_do_repositorio(url_base, "versao.json", marca_tempo)
                               .decode("utf-8"))
        versao_publicada = str(manifesto["versao"])
        if versao_como_numeros(versao_publicada) <= versao_como_numeros(VERSAO_PROGRAMA):
            registar_atualizacao(f"sem versão nova (instalada {VERSAO_PROGRAMA}, "
                                 f"publicada {versao_publicada})")
            return False
        registar_atualizacao(f"versão nova encontrada: {versao_publicada}; a descarregar")
        conteudo_novo = descarregar_do_repositorio(url_base, manifesto["ficheiro"], marca_tempo)
        # 1) ficheiro completo e igual ao publicado
        if len(conteudo_novo) != int(manifesto["tamanho"]):
            raise ValueError(f"tamanho errado ({len(conteudo_novo)} em vez de {manifesto['tamanho']})")
        if hashlib.sha256(conteudo_novo).hexdigest() != manifesto["sha256"]:
            raise ValueError("assinatura SHA-256 não confere")
        # 2) código Python válido e com a versão anunciada
        codigo_novo = conteudo_novo.decode("utf-8")
        compile(codigo_novo, "widget_tempo.pyw", "exec")
        if f'VERSAO_PROGRAMA = "{versao_publicada}"' not in codigo_novo:
            raise ValueError("a versão dentro do ficheiro não corresponde ao anúncio")
        # 3) substituir com segurança: cópia da versão atual + troca atómica
        caminho_atual = os.path.abspath(__file__)
        caminho_temporario = caminho_atual + ".novo"
        caminho_anterior = os.path.join(os.path.dirname(caminho_atual), "widget_tempo_anterior.pyw")
        with open(caminho_temporario, "wb") as ficheiro_temporario:
            ficheiro_temporario.write(conteudo_novo)
        import shutil
        shutil.copy2(caminho_atual, caminho_anterior)
        os.replace(caminho_temporario, caminho_atual)
        registar_atualizacao(f"atualizado de {VERSAO_PROGRAMA} para {versao_publicada}")
        return True
    except Exception as erro:
        registar_atualizacao(f"verificação falhou (fica a versão {VERSAO_PROGRAMA}): {erro}")
        return False


def reiniciar_widget():
    """Arranca a versão nova (que espera que esta feche) e termina esta."""
    import subprocess
    executavel = sys.executable
    pythonw = os.path.join(os.path.dirname(executavel), "pythonw.exe")
    if os.path.exists(pythonw):
        executavel = pythonw
    registar("[arranque] a reiniciar para abrir a versão nova")
    subprocess.Popen([executavel, os.path.abspath(__file__), "--apos-atualizacao"],
                     cwd=os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- interface

def executar_widget():
    import tkinter as tk
    import tkinter.font as tkfont

    if ja_esta_aberto(segundos_de_espera=15 if "--apos-atualizacao" in sys.argv else 0):
        registar(f"[arranque] versão {VERSAO_PROGRAMA}: já havia um widget aberto, este fecha")
        return
    registar(f"[arranque] versão {VERSAO_PROGRAMA} aberta"
             + (" (depois de atualizar)" if "--apos-atualizacao" in sys.argv else ""))

    try:  # texto nítido em ecrãs com escala (Windows)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    config = ler_config()
    tema_ativo = tema_escolhido(config)
    paleta = PALETAS[tema_ativo]
    COR_FUNDO, COR_FUNDO_HOJE, COR_DICA, COR_MARCA = (paleta["fundo"], paleta["fundo_hoje"],
                                                      paleta["dica"], paleta["marca"])
    # fundo dos dias bons para secar: um tom por ponto de score (5 = ténue ... 10 = forte)
    COR_FUNDO_SECAGEM_POR_SCORE = paleta["secagem"]
    COR_TEXTO_SECAGEM = paleta["texto_secagem"]
    COR_TEXTO, COR_TEXTO_APAGADO = paleta["texto"], paleta["texto_apagado"]
    COR_LARANJA, COR_AZUL, COR_VERMELHO = paleta["laranja"], paleta["azul"], paleta["vermelho"]
    TIPO_LETRA = "Segoe UI"

    cache = ler_cache()
    resultados_dos_pedidos = queue.Queue()

    janela = tk.Tk()
    janela.title("Previsão do tempo")
    janela.overrideredirect(True)
    janela.configure(bg=COR_FUNDO)
    janela.attributes("-alpha", 0.93)
    janela.attributes("-topmost", bool(config["sempre_visivel"]))

    escala_ecra = janela.winfo_fpixels("1i") / 96.0
    tamanhos_icone = sorted(next(iter(ICONES_PNG.values())).keys())
    tamanho_icone = next((t for t in tamanhos_icone if t >= 44 * escala_ecra * 0.97),
                         tamanhos_icone[-1])
    imagens_icone = {nome: tk.PhotoImage(data=png_por_tamanho[tamanho_icone])
                     for nome, png_por_tamanho in ICONES_PNG.items()}
    imagens_algarismo = {caracter: tk.PhotoImage(data=png)
                         for caracter, png in GLIFOS_PNG[tamanho_icone].items()}
    tamanho_icone_pequeno = next((t for t in tamanhos_icone if t >= 30 * escala_ecra * 0.97),
                                 tamanhos_icone[-1])
    imagens_icone_pequeno = {nome: tk.PhotoImage(data=png_por_tamanho[tamanho_icone_pequeno])
                             for nome, png_por_tamanho in ICONES_PNG.items()}
    tamanho_tshirt = next((t for t in sorted(TSHIRT_PNG) if t >= 16 * escala_ecra * 0.97), max(TSHIRT_PNG))
    imagem_tshirt = tk.PhotoImage(data=TSHIRT_PNG[tamanho_tshirt])

    def sobrepor_temperatura(tela_icone, temperatura):
        """Escreve a temperatura no centro do ícone com algarismos translúcidos."""
        imagens = [imagens_algarismo[c] for c in f"{round(temperatura)}°" if c in imagens_algarismo]
        margem_transparente = 6
        largura_total = sum(i.width() for i in imagens) - margem_transparente * (len(imagens) - 1)
        posicao_x = (tamanho_icone - largura_total) / 2
        for imagem in imagens:
            tela_icone.create_image(posicao_x, tamanho_icone * 0.56, image=imagem, anchor="w")
            posicao_x += imagem.width() - margem_transparente

    # linha fina da cor da marca no topo (o único toque de laranja)
    # Acompanha os cantos arredondados do Windows 11 (raio de 8 px, à escala do ecrã).
    RAIO_CANTOS = max(4, round(8 * escala_ecra))
    ESPESSURA_LINHA = max(2, round(2 * escala_ecra))

    def misturar_cores(cor_a, cor_b, proporcao_a):
        """Cor entre a e b (proporcao_a = 1 dá a cor a), para suavizar a curva."""
        canais_a = [int(cor_a[posicao:posicao + 2], 16) for posicao in (1, 3, 5)]
        canais_b = [int(cor_b[posicao:posicao + 2], 16) for posicao in (1, 3, 5)]
        return "#" + "".join(f"{round(canal_a * proporcao_a + canal_b * (1 - proporcao_a)):02x}"
                             for canal_a, canal_b in zip(canais_a, canais_b))

    def imagem_do_canto(lado):
        """Quarto de círculo laranja (antisserrilhado) para o canto superior esquerdo ou direito."""
        imagem = tk.PhotoImage(width=RAIO_CANTOS, height=RAIO_CANTOS)
        amostras_por_lado = 4
        for linha_pixel in range(RAIO_CANTOS):
            cores_da_linha = []
            for coluna_pixel in range(RAIO_CANTOS):
                amostras_na_linha_laranja = 0
                for amostra_y in range(amostras_por_lado):
                    for amostra_x in range(amostras_por_lado):
                        ponto_x = coluna_pixel + (amostra_x + 0.5) / amostras_por_lado
                        ponto_y = linha_pixel + (amostra_y + 0.5) / amostras_por_lado
                        distancia_ao_centro = math.hypot(RAIO_CANTOS - ponto_x, RAIO_CANTOS - ponto_y)
                        if RAIO_CANTOS - ESPESSURA_LINHA <= distancia_ao_centro <= RAIO_CANTOS:
                            amostras_na_linha_laranja += 1
                proporcao = amostras_na_linha_laranja / amostras_por_lado ** 2
                cores_da_linha.append(misturar_cores(COR_MARCA, COR_FUNDO, proporcao))
            if lado == "direito":
                cores_da_linha.reverse()
            imagem.put("{" + " ".join(cores_da_linha) + "}", to=(0, linha_pixel))
        return imagem

    imagens_cantos = {"esquerdo": imagem_do_canto("esquerdo"), "direito": imagem_do_canto("direito")}
    tela_linha_topo = tk.Canvas(janela, bg=COR_FUNDO, highlightthickness=0, height=RAIO_CANTOS, width=1)
    tela_linha_topo.pack(fill="x")

    def desenhar_linha_topo(_evento=None):
        largura = tela_linha_topo.winfo_width()
        tela_linha_topo.delete("all")
        tela_linha_topo.create_image(0, 0, image=imagens_cantos["esquerdo"], anchor="nw")
        tela_linha_topo.create_image(largura, 0, image=imagens_cantos["direito"], anchor="ne")
        tela_linha_topo.create_rectangle(RAIO_CANTOS, 0, largura - RAIO_CANTOS, ESPESSURA_LINHA - 1,
                                         fill=COR_MARCA, outline=COR_MARCA)
    tela_linha_topo.bind("<Configure>", desenhar_linha_topo)
    corpo = tk.Frame(janela, bg=COR_FUNDO, padx=12)
    corpo.pack(pady=(max(0, 8 - RAIO_CANTOS + ESPESSURA_LINHA), 8))

    def arredondar_cantos():
        """Cantos arredondados no Windows 11 (no Windows 10 não faz nada)."""
        try:
            import ctypes
            identificador_janela = ctypes.windll.user32.GetParent(janela.winfo_id())
            preferencia_cantos = ctypes.c_int(2)   # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(identificador_janela, 33,
                                                       ctypes.byref(preferencia_cantos), 4)
        except Exception as erro:
            registar(f"[aspeto] cantos arredondados indisponíveis ({erro})")
    if sys.platform == "win32":
        janela.after(200, arredondar_cantos)

    # --- arrastar e clicar
    arrasto = {"desvio_x": 0, "desvio_y": 0, "inicio_x": -99, "inicio_y": -99}

    def e_controlo_de_escolha(elemento):
        return isinstance(elemento, (tk.Entry, tk.Listbox))

    def iniciar_arrasto(evento):
        if e_controlo_de_escolha(evento.widget):
            arrasto["inicio_x"] = arrasto["inicio_y"] = None
            return
        arrasto["desvio_x"] = evento.x_root - janela.winfo_x()
        arrasto["desvio_y"] = evento.y_root - janela.winfo_y()
        arrasto["inicio_x"], arrasto["inicio_y"] = evento.x_root, evento.y_root

    def arrastar(evento):
        if arrasto["inicio_x"] is None:
            return
        janela.geometry(f"+{evento.x_root - arrasto['desvio_x']}+{evento.y_root - arrasto['desvio_y']}")

    def terminar_arrasto(evento):
        if arrasto["inicio_x"] is None or e_controlo_de_escolha(evento.widget):
            return
        foi_clique = (abs(evento.x_root - arrasto["inicio_x"]) <= 3
                      and abs(evento.y_root - arrasto["inicio_y"]) <= 3)
        if foi_clique:
            if estado_vista["em_animacao"]:
                return
            if estado_vista["escolha"] is not None:
                if getattr(evento.widget, "e_voltar_da_escolha", False):
                    voltar_na_escolha()
                return
            if estado_vista["dia_em_detalhe"] is not None:
                deslizar_para(None)  # no detalhe, qualquer clique volta aos 5 dias
            elif evento.widget is estado_vista["titulo"]:
                abrir_escolha_local()   # "‹ 📍 localidade": escolher outra
            else:
                indice_dia = getattr(evento.widget, "indice_dia", None)
                if indice_dia is not None:
                    deslizar_para(indice_dia)
            return
        config["posicao"] = [janela.winfo_x(), janela.winfo_y()]
        gravar_json(CAMINHO_CONFIG, config)

    # --- menu do botão direito
    opcao_sempre_visivel = tk.BooleanVar(value=bool(config["sempre_visivel"]))

    def alternar_sempre_visivel():
        config["sempre_visivel"] = opcao_sempre_visivel.get()
        janela.attributes("-topmost", opcao_sempre_visivel.get())
        gravar_json(CAMINHO_CONFIG, config)

    menu = tk.Menu(janela, tearoff=0)
    menu.add_command(label="Atualizar agora", command=lambda: pedir_atualizacao(manual=True))

    def abrir_registo():
        registar("[menu] registo aberto pelo utilizador")
        try:
            os.startfile(CAMINHO_REGISTO)  # abre no programa associado (Bloco de Notas)
        except Exception as erro:
            registar(f"[menu] não consegui abrir o registo ({erro})")

    menu.add_command(label="Ver registo", command=abrir_registo)
    menu.add_checkbutton(label="Sempre visível", variable=opcao_sempre_visivel,
                         command=alternar_sempre_visivel)
    if sys.platform == "win32":
        opcao_arranque = tk.BooleanVar(value=arranque_ativo())

        def alternar_arranque():
            try:
                definir_arranque(opcao_arranque.get())
            except Exception:
                opcao_arranque.set(arranque_ativo())

        menu.add_checkbutton(label="Iniciar com o Windows", variable=opcao_arranque,
                             command=alternar_arranque)
    # tema: automático (segue o Windows), escuro ou claro; mudar reabre o widget
    opcao_tema = tk.StringVar(value=config.get("tema", "automatico"))

    def mudar_tema():
        config["tema"] = opcao_tema.get()
        gravar_json(CAMINHO_CONFIG, config)
        if tema_escolhido(config) != tema_ativo:
            registar(f"[aspeto] tema mudado para {config['tema']}: a reabrir o widget")
            reiniciar_widget()
            janela.destroy()

    menu_tema = tk.Menu(menu, tearoff=0)
    for valor_tema, nome_tema in (("automatico", "Automático (como o Windows)"),
                                  ("escuro", "Escuro"), ("claro", "Claro")):
        menu_tema.add_radiobutton(label=nome_tema, value=valor_tema, variable=opcao_tema,
                                  command=mudar_tema)
    menu.add_cascade(label="Tema", menu=menu_tema)

    def abrir_pagina_de_apoio():
        import webbrowser
        registar("[menu] página de apoio (Ko-fi) aberta")
        webbrowser.open("https://ko-fi.com/secaroupa")
    menu.add_command(label="☕ Paga-me um café", command=abrir_pagina_de_apoio)

    def seguir_tema_do_windows():
        """No modo automático, se o Windows mudar de claro para escuro (ou vice-versa),
        o widget acompanha."""
        if config.get("tema", "automatico") == "automatico" and tema_do_windows() != tema_ativo:
            registar("[aspeto] o Windows mudou de tema: a reabrir o widget")
            reiniciar_widget()
            janela.destroy()
            return
        janela.after(60 * 1000, seguir_tema_do_windows)
    janela.after(60 * 1000, seguir_tema_do_windows)

    menu.add_separator()
    menu.add_command(label="Sair", command=janela.destroy)

    def ligar_rato(janela_principal):
        # ligações só na janela principal: valem para todos os elementos dentro dela
        # (ligar também cada elemento faria cada clique contar duas vezes)
        janela_principal.bind("<ButtonPress-1>", iniciar_arrasto)
        janela_principal.bind("<B1-Motion>", arrastar)
        janela_principal.bind("<ButtonRelease-1>", terminar_arrasto)
        janela_principal.bind("<Button-3>", lambda evento: menu.tk_popup(evento.x_root, evento.y_root))

    # --- dica ao passar o rato: aparece numa linha, no espaço livre ao lado do título.
    # Se não couber, o texto desliza da direita para a esquerda (como um letreiro).
    dica_aberta = {"texto": None, "posicao_x": 0, "largura_texto": 0, "animacao": None}
    VELOCIDADE_LETREIRO_MS = 25      # 1 píxel a cada 25 ms
    PAUSA_LETREIRO_MS = 1200         # pausa no início e no fim do texto

    def mostrar_dica(_evento, texto):
        esconder_dica()
        tela = estado_vista.get("tela_dica")
        if tela is None or not tela.winfo_exists():
            return
        texto_numa_linha = "  ·  ".join(parte.strip() for parte in texto.split("\n") if parte.strip())
        dica_aberta["texto"] = tela.create_text(0, tela.winfo_height() // 2, text=texto_numa_linha,
                                                anchor="w", fill=COR_TEXTO, font=(TIPO_LETRA, 9))
        caixa = tela.bbox(dica_aberta["texto"])
        dica_aberta["largura_texto"] = caixa[2] - caixa[0] if caixa else 0
        dica_aberta["posicao_x"] = 0
        if dica_aberta["largura_texto"] > tela.winfo_width():
            dica_aberta["animacao"] = janela.after(PAUSA_LETREIRO_MS, deslizar_dica)

    def deslizar_dica():
        tela = estado_vista.get("tela_dica")
        if dica_aberta["texto"] is None or tela is None or not tela.winfo_exists():
            return
        posicao_final = tela.winfo_width() - dica_aberta["largura_texto"]
        if dica_aberta["posicao_x"] <= posicao_final:
            # chegou ao fim: pausa e recomeça do início
            def recomecar():
                if dica_aberta["texto"] is None:
                    return
                tela.move(dica_aberta["texto"], -dica_aberta["posicao_x"], 0)
                dica_aberta["posicao_x"] = 0
                dica_aberta["animacao"] = janela.after(PAUSA_LETREIRO_MS, deslizar_dica)
            dica_aberta["animacao"] = janela.after(PAUSA_LETREIRO_MS, recomecar)
            return
        tela.move(dica_aberta["texto"], -1, 0)
        dica_aberta["posicao_x"] -= 1
        dica_aberta["animacao"] = janela.after(VELOCIDADE_LETREIRO_MS, deslizar_dica)

    def esconder_dica(_evento=None):
        if dica_aberta["animacao"] is not None:
            janela.after_cancel(dica_aberta["animacao"])
            dica_aberta["animacao"] = None
        tela = estado_vista.get("tela_dica")
        if dica_aberta["texto"] is not None and tela is not None and tela.winfo_exists():
            tela.delete(dica_aberta["texto"])
        dica_aberta["texto"] = None

    def cor_do_vento(nos):
        if nos is None:
            return COR_TEXTO_APAGADO
        if nos >= 22:
            return COR_VERMELHO
        if nos >= 15:
            return COR_LARANJA
        return COR_AZUL

    # --- vistas: grelha dos 5 dias e detalhe de 4 em 4 horas (entra pela direita)
    estado_vista = {
        "dia_em_detalhe": None,   # índice do dia aberto em detalhe; None = grelha dos 5 dias
        "em_animacao": False,
        "molduras": [],           # [grelha dos 5 dias, detalhe do dia 0, detalhe do dia 1, ...]
        "dias": [],
        "titulo": None,
        "largura_area": 0,
        # ecrã de escolha da localidade: None = fechado; senão {"distrito": None ou nome}
        "escolha": None,
    }

    def construir_detalhe(area_vistas, dia):
        moldura = tk.Frame(area_vistas, bg=COR_FUNDO)
        blocos_4h = dia.get("blocos_4h") or []
        if not blocos_4h:
            tk.Label(moldura, text="Detalhe disponível após a próxima atualização…",
                     bg=COR_FUNDO, fg=COR_TEXTO_APAGADO, font=(TIPO_LETRA, 9)
                     ).grid(row=0, column=0, pady=24)
            return moldura
        for linha, etiqueta in enumerate(["", "", "°C", "Vento (raj.)", "Chuva"]):
            tk.Label(moldura, text=etiqueta, bg=COR_FUNDO, fg=COR_TEXTO_APAGADO,
                     font=(TIPO_LETRA, 8), anchor="e"
                     ).grid(row=linha, column=0, sticky="e", padx=(0, 6))
        hora_atual = datetime.datetime.now().hour
        for coluna, bloco in enumerate(blocos_4h, start=1):
            bloco_ja_passou = (dia["nome_dia"] == "Hoje"
                               and int(bloco["hora"][:2]) + 4 <= hora_atual)
            cor_principal = COR_TEXTO_APAGADO if bloco_ja_passou else COR_TEXTO
            cor_forcada = COR_TEXTO_APAGADO if bloco_ja_passou else None

            def colocar(linha, elemento):
                elemento.grid(row=linha, column=coluna, sticky="nsew", ipadx=3)

            colocar(0, tk.Label(moldura, text=bloco["hora"], bg=COR_FUNDO, fg=cor_principal,
                                font=(TIPO_LETRA, 9, "bold"), pady=3))
            icone = tk.Label(moldura, bg=COR_FUNDO,
                             image=imagens_icone_pequeno.get(bloco["icone"],
                                                             imagens_icone_pequeno["nublado"]))
            icone.bind("<Enter>", lambda evento, texto=bloco["descricao"]: mostrar_dica(evento, texto))
            icone.bind("<Leave>", esconder_dica)
            colocar(1, icone)
            colocar(2, tk.Label(moldura, text=formatar_numero(bloco["temperatura"], "°"),
                                bg=COR_FUNDO, fg=cor_principal, font=(TIPO_LETRA, 10, "bold")))
            celula_vento = tk.Frame(moldura, bg=COR_FUNDO)
            conjunto_vento = tk.Frame(celula_vento, bg=COR_FUNDO)
            conjunto_vento.pack()
            tk.Label(conjunto_vento, text=formatar_numero(bloco["vento_nos"]), bg=COR_FUNDO,
                     fg=cor_forcada or cor_do_vento(bloco["vento_nos"]),
                     font=(TIPO_LETRA, 10, "bold")).pack(side="left")
            tk.Label(conjunto_vento, text=f"({formatar_numero(bloco['rajada_nos'])})", bg=COR_FUNDO,
                     fg=cor_forcada or cor_do_vento(bloco["rajada_nos"]),
                     font=(TIPO_LETRA, 9)).pack(side="left", padx=(2, 0))
            colocar(3, celula_vento)
            hora_bloco = int(bloco["hora"][:2])
            bloco_com_nevoeiro = any(hora_bloco <= hora < hora_bloco + 4
                                     for hora in dia.get("nevoeiro_horas") or [])
            prob_chuva_bloco = bloco["prob_chuva"] or 0
            if bloco_com_nevoeiro and prob_chuva_bloco <= NEVOEIRO_PROB_CHUVA_MAXIMA_SO_ICONE:
                texto_chuva = "🌫️"   # nevoeiro sem chuva relevante: só o símbolo
            elif bloco_com_nevoeiro:
                texto_chuva = f"🌫️ {formatar_numero(bloco['prob_chuva'], '%')}"  # pode chuviscar
            else:
                texto_chuva = formatar_numero(bloco["prob_chuva"], "%")
            celula_chuva = tk.Label(moldura, text=texto_chuva,
                                    bg=COR_FUNDO, fg=cor_forcada or COR_AZUL, font=(TIPO_LETRA, 9))
            if bloco_com_nevoeiro:
                # explica o 🌫️ ao passar o rato
                texto_nevoeiro = ("🌫️ Nevoeiro previsto neste bloco\n"
                                  "O ar fica saturado de humidade: a roupa não seca e o chão\n"
                                  "pode ficar molhado, mesmo sem chover.\n"
                                  f"Probabilidade de chuva: {formatar_numero(bloco['prob_chuva'], '%')}")
                celula_chuva.bind("<Enter>", lambda evento, texto=texto_nevoeiro: mostrar_dica(evento, texto))
                celula_chuva.bind("<Leave>", esconder_dica)
            colocar(4, celula_chuva)
        return moldura

    def atualizar_titulo():
        titulo = estado_vista["titulo"]
        if titulo is None:
            return
        if estado_vista["dia_em_detalhe"] is None:
            titulo.config(text=f"‹  📍 {config['nome_local']}", cursor="hand2", image="")
        else:
            indice_dia = estado_vista["dia_em_detalhe"]
            dia = estado_vista["dias"][indice_dia]
            # no detalhe, o título é só o dia (com a t-shirt se for o melhor);
            # a nota, as horas e o porquê aparecem ao passar o rato
            e_o_melhor = indice_dia == indice_melhor_dia_secagem(estado_vista["dias"])
            titulo.config(text=f"‹  {dia['nome_dia']} ", cursor="hand2",
                          image=imagem_tshirt if e_o_melhor else "", compound="right")

    def texto_dica_do_titulo():
        """Na grelha: atualização, fontes e versão. No detalhe: porque é (ou não) bom dia."""
        indice_dia = estado_vista["dia_em_detalhe"]
        if indice_dia is None:
            return estado_vista.get("texto_info", "")
        veredicto, frase = explicacao_do_dia(estado_vista["dias"], indice_dia,
                                             indice_melhor_dia_secagem(estado_vista["dias"]))
        return f"{veredicto}\n{frase}" if frase else veredicto

    def deslizar_para(indice_dia):
        """indice_dia = dia a mostrar em detalhe; None = voltar à grelha dos 5 dias."""
        if estado_vista["em_animacao"] or not estado_vista["molduras"]:
            return
        largura = estado_vista["largura_area"]
        molduras = estado_vista["molduras"]
        if indice_dia is not None:
            moldura_que_sai, moldura_que_entra, sentido = molduras[0], molduras[indice_dia + 1], -1
            if not estado_vista["dias"][indice_dia].get("blocos_4h"):
                pedir_atualizacao(manual=True)
        else:
            moldura_que_sai = molduras[estado_vista["dia_em_detalhe"] + 1]
            moldura_que_entra, sentido = molduras[0], 1
        estado_vista["dia_em_detalhe"] = indice_dia
        atualizar_titulo()
        esconder_dica()
        moldura_que_entra.place(x=moldura_que_entra.posicao_x - sentido * largura, y=0)
        estado_vista["em_animacao"] = True
        total_passos = 14

        def passo_da_animacao(numero_passo):
            progresso = 1 - (1 - numero_passo / total_passos) ** 3  # abranda no fim
            moldura_que_sai.place(x=moldura_que_sai.posicao_x + sentido * largura * progresso, y=0)
            moldura_que_entra.place(
                x=moldura_que_entra.posicao_x - sentido * largura * (1 - progresso), y=0)
            if numero_passo < total_passos:
                janela.after(15, lambda: passo_da_animacao(numero_passo + 1))
            else:
                moldura_que_sai.place_forget()
                estado_vista["em_animacao"] = False
        passo_da_animacao(1)

    # --- desenhar tudo
    ETIQUETAS_LINHAS_GRELHA = ["", "", "°C", "Vento (raj.)", "Chuva"]

    # --- ecrã de escolha da localidade (como na app web): distritos, concelhos e pesquisa
    TEXTO_SUGESTAO_PESQUISA = {None: "Procurar localidade em todo o país…",
                               "distrito": "Procurar freguesia ou localidade…"}
    pesquisa = {"temporizador": None, "itens": []}

    def abrir_escolha_local():
        esconder_dica()
        estado_vista["escolha"] = {"distrito": None}
        estado_vista["dia_em_detalhe"] = None
        desenhar()

    def voltar_na_escolha():
        escolha = estado_vista["escolha"]
        if escolha["distrito"] is not None:
            escolha["distrito"] = None
            desenhar()
        elif config.get("ja_escolheu_local"):
            estado_vista["escolha"] = None   # volta à previsão sem mudar nada
            desenhar()

    def preencher_lista(itens):
        """itens: lista de (texto, acao) com acao = ("distrito", nome) / ("local", dados)."""
        pesquisa["itens"] = itens
        lista = estado_vista.get("lista_escolha")
        if lista is None or not lista.winfo_exists():
            return
        lista.delete(0, "end")
        for texto, _acao in itens:
            lista.insert("end", texto)

    def itens_iniciais():
        distrito = estado_vista["escolha"]["distrito"]
        if distrito is None:
            return [(nome, ("distrito", nome)) for nome in lista_de_distritos()]
        concelhos = sorted((concelho for concelho in CONCELHOS_PORTUGAL if concelho[0] == distrito),
                           key=lambda concelho: sem_acentos(concelho[1]))
        return [(nome, ("local", {"nome": nome, "distrito": distrito_concelho,
                                  "latitude": latitude, "longitude": longitude}))
                for distrito_concelho, nome, latitude, longitude in concelhos]

    def ao_escrever_pesquisa(_evento=None):
        if pesquisa["temporizador"] is not None:
            janela.after_cancel(pesquisa["temporizador"])
            pesquisa["temporizador"] = None
        campo = estado_vista.get("campo_pesquisa")
        texto = campo.get().strip() if campo is not None and getattr(campo, "tem_texto", False) else ""
        if len(texto) < 3:
            preencher_lista(itens_iniciais())
            return
        distrito = estado_vista["escolha"]["distrito"]

        def procurar_em_segundo_plano():
            try:
                localidades = procurar_localidades(texto, distrito)
                resultados_dos_pedidos.put({"resultados_pesquisa": localidades, "texto": texto})
            except Exception as erro:
                registar(f"[pesquisa] falhou ({erro})")
                resultados_dos_pedidos.put({"resultados_pesquisa": None, "texto": texto})

        def iniciar_pesquisa():
            pesquisa["temporizador"] = None
            preencher_lista([("A procurar…", None)])
            threading.Thread(target=procurar_em_segundo_plano, daemon=True).start()
        pesquisa["temporizador"] = janela.after(500, iniciar_pesquisa)

    def mostrar_resultados_pesquisa(resultado):
        campo = estado_vista.get("campo_pesquisa")
        if estado_vista["escolha"] is None or campo is None or not campo.winfo_exists():
            return
        if campo.get().strip() != resultado["texto"]:
            return   # entretanto escreveu outra coisa
        localidades = resultado["resultados_pesquisa"]
        if localidades is None:
            preencher_lista([("Não consegui procurar. Há internet?", None)])
        elif not localidades:
            preencher_lista([("Nada encontrado.", None)])
        else:
            preencher_lista([(f"{local['nome']}  —  {local['descricao']}", ("local", local))
                             for local in localidades])

    def ao_escolher_da_lista(_evento=None):
        lista = estado_vista.get("lista_escolha")
        selecao = lista.curselection() if lista is not None else ()
        if not selecao or selecao[0] >= len(pesquisa["itens"]):
            return
        _texto, acao = pesquisa["itens"][selecao[0]]
        if acao is None:
            return
        tipo, valor = acao
        if tipo == "distrito":
            estado_vista["escolha"]["distrito"] = valor
            desenhar()
            return
        configurar_local(config, valor["nome"], valor["distrito"], valor["latitude"], valor["longitude"])
        config["ja_escolheu_local"] = True
        gravar_json(CAMINHO_CONFIG, config)
        registar(f"[local] escolhido {valor['nome']} ({valor['distrito']}); avisos "
                 f"{config['area_aviso_ipma'] or '—'}, aeroporto {config['estacao_metar'] or '—'}")
        # a previsão guardada era da localidade anterior
        cache.clear()
        cache["versao"] = VERSAO_CACHE
        gravar_json(CAMINHO_CACHE, cache)
        estado_vista["escolha"] = None
        desenhar()
        threading.Thread(target=pedir_previsoes, daemon=True).start()
        threading.Thread(target=pedir_observacao, daemon=True).start()

    def desenhar_escolha_local():
        distrito = estado_vista["escolha"]["distrito"]
        pode_voltar = distrito is not None or config.get("ja_escolheu_local")
        linha_titulo = tk.Frame(corpo, bg=COR_FUNDO)
        linha_titulo.pack(fill="x", pady=(0, 6))
        titulo = tk.Label(linha_titulo, text=("‹  " if pode_voltar else "") + (distrito or "Onde queres ver o tempo?"),
                          bg=COR_FUNDO, fg=COR_TEXTO, font=(TIPO_LETRA, 10, "bold"), anchor="w",
                          cursor="hand2" if pode_voltar else "")
        titulo.e_voltar_da_escolha = pode_voltar
        titulo.pack(side="left")
        estado_vista["titulo"] = titulo
        estado_vista["tela_dica"] = None

        sugestao = TEXTO_SUGESTAO_PESQUISA["distrito" if distrito else None]
        campo = tk.Entry(corpo, bg=COR_FUNDO_HOJE, fg=COR_TEXTO_APAGADO, insertbackground=COR_TEXTO,
                         relief="flat", font=(TIPO_LETRA, 10), width=34)
        campo.insert(0, sugestao)
        campo.tem_texto = False
        campo.pack(fill="x", ipady=4, pady=(0, 6))

        def ao_entrar_no_campo(_evento=None):
            campo.focus_force()
            if not campo.tem_texto:
                campo.delete(0, "end")
                campo.config(fg=COR_TEXTO)
                campo.tem_texto = True

        def ao_sair_do_campo(_evento=None):
            if campo.tem_texto and not campo.get().strip():
                campo.tem_texto = False
                campo.config(fg=COR_TEXTO_APAGADO)
                campo.insert(0, sugestao)
        campo.bind("<Button-1>", ao_entrar_no_campo)
        campo.bind("<FocusIn>", ao_entrar_no_campo)
        campo.bind("<FocusOut>", ao_sair_do_campo)
        campo.bind("<KeyRelease>", ao_escrever_pesquisa)
        estado_vista["campo_pesquisa"] = campo

        lista = tk.Listbox(corpo, bg=COR_FUNDO, fg=COR_TEXTO, selectbackground=COR_MARCA,
                           selectforeground="#ffffff", activestyle="none", relief="flat",
                           borderwidth=0, highlightthickness=0, font=(TIPO_LETRA, 10),
                           height=9, width=34, cursor="hand2")
        lista.pack(fill="both", expand=True)
        lista.bind("<<ListboxSelect>>", ao_escolher_da_lista)
        estado_vista["lista_escolha"] = lista
        preencher_lista(itens_iniciais())
        if not pode_voltar:
            dica = "Escolhe o distrito ou escreve o nome da tua terra."
        else:
            dica = "Escolhe o concelho ou procura uma freguesia." if distrito else "Escolhe o distrito ou procura."
        tk.Label(corpo, text=dica, bg=COR_FUNDO, fg=COR_TEXTO_APAGADO,
                 font=(TIPO_LETRA, 8), anchor="w").pack(fill="x", pady=(6, 0))

    def desenhar():
        esconder_dica()
        for elemento in corpo.winfo_children():
            elemento.destroy()
        estado_vista["em_animacao"] = False
        if estado_vista["escolha"] is not None:
            desenhar_escolha_local()
            return

        linha_titulo = tk.Frame(corpo, bg=COR_FUNDO)
        linha_titulo.pack(fill="x", pady=(0, 4))
        estado_vista["titulo"] = tk.Label(linha_titulo, text="", bg=COR_FUNDO, fg=COR_TEXTO,
                                          font=(TIPO_LETRA, 10, "bold"), anchor="w")
        estado_vista["titulo"].pack(side="left")
        # espaço livre ao lado do título, onde aparecem as dicas
        estado_vista["tela_dica"] = tk.Canvas(linha_titulo, bg=COR_FUNDO, highlightthickness=0,
                                              width=1, height=int(18 * escala_ecra))
        estado_vista["tela_dica"].pack(side="left", fill="x", expand=True, padx=(12, 0))

        dias_accuweather = dias_da_cache(cache, "accuweather")
        dias_open_meteo = dias_da_cache(cache, "open_meteo")
        dias = juntar_fontes(dias_accuweather, dias_open_meteo)
        estado_vista["dias"] = dias
        if estado_vista["dia_em_detalhe"] is not None and estado_vista["dia_em_detalhe"] >= len(dias):
            estado_vista["dia_em_detalhe"] = None

        observacao = (cache.get("observacao_aeroporto") or {}).get("medicao") or {}
        observacao_recente = bool(
            observacao.get("temperatura") is not None and observacao.get("medido_em")
            and datetime.datetime.now() - datetime.datetime.fromtimestamp(observacao["medido_em"])
            < datetime.timedelta(hours=2))

        area_vistas = tk.Frame(corpo, bg=COR_FUNDO)  # área onde as vistas deslizam
        area_vistas.pack()
        grelha = tk.Frame(area_vistas, bg=COR_FUNDO)

        if not dias:
            tk.Label(grelha, text="Sem dados ainda — a obter previsão…", bg=COR_FUNDO,
                     fg=COR_TEXTO_APAGADO, font=(TIPO_LETRA, 9)).grid(row=0, column=0)
        else:
            for linha, etiqueta in enumerate(ETIQUETAS_LINHAS_GRELHA):
                tk.Label(grelha, text=etiqueta, bg=COR_FUNDO, fg=COR_TEXTO_APAGADO,
                         font=(TIPO_LETRA, 8), anchor="e"
                         ).grid(row=linha, column=0, sticky="e", padx=(0, 6))

            indice_dia_secagem = indice_melhor_dia_secagem(dias)
            for coluna, dia in enumerate(dias, start=1):
                periodo = dia.get("secagem") or {}
                score_secagem = periodo.get("score") if periodo.get("dia_bom") else None
                if score_secagem is not None:
                    pontos_secagem = min(10, max(5, arredondar_score(score_secagem)))
                    cor_fundo_coluna = COR_FUNDO_SECAGEM_POR_SCORE[pontos_secagem]
                elif dia["nome_dia"] == "Hoje":
                    cor_fundo_coluna = COR_FUNDO_HOJE
                else:
                    cor_fundo_coluna = COR_FUNDO

                def colocar(linha, elemento):
                    elemento.grid(row=linha, column=coluna, sticky="nsew", ipadx=4)

                # o melhor dia para secar leva o 👕 junto ao nome
                e_o_melhor_dia = coluna - 1 == indice_dia_secagem
                etiqueta_dia = tk.Label(grelha, text=dia["nome_dia"] + (" " if e_o_melhor_dia else ""),
                                        image=imagem_tshirt if e_o_melhor_dia else "", compound="right",
                                        bg=cor_fundo_coluna, fg=COR_TEXTO, font=(TIPO_LETRA, 9, "bold"),
                                        pady=3, cursor="hand2")
                etiqueta_dia.indice_dia = coluna - 1
                if coluna - 1 == indice_dia_secagem:
                    veredicto_melhor, frase_melhor = explicacao_do_dia(dias, indice_dia_secagem, indice_dia_secagem)
                    texto_melhor = f"{veredicto_melhor}\n{frase_melhor}" if frase_melhor else veredicto_melhor
                    etiqueta_dia.bind("<Enter>", lambda evento, texto=texto_melhor: mostrar_dica(evento, texto))
                    etiqueta_dia.bind("<Leave>", esconder_dica)
                colocar(0, etiqueta_dia)

                imagem = imagens_icone.get(dia["icone"], imagens_icone["nublado"])
                texto_dica = dia["descricao"]
                if dia.get("nevoeiro_horas"):
                    texto_dica += f"\n🌫️ Nevoeiro previsto {texto_horas_de_nevoeiro(dia['nevoeiro_horas'])}"
                if periodo.get("score") is not None:
                    texto_dica += f"\nSecar roupa {arredondar_score(periodo['score'])}/10"
                if dia["nome_dia"] == "Hoje" and observacao_recente:
                    # ícone de hoje com a temperatura medida sobreposta (algarismos translúcidos)
                    icone = tk.Canvas(grelha, width=tamanho_icone, height=tamanho_icone,
                                      bg=cor_fundo_coluna, highlightthickness=0)
                    icone.create_image(tamanho_icone // 2, tamanho_icone // 2, image=imagem)
                    sobrepor_temperatura(icone, observacao["temperatura"])
                    hora_medicao = datetime.datetime.fromtimestamp(observacao["medido_em"])
                    texto_dica += (
                        f"\nAgora: {formatar_numero(observacao['temperatura'])}° medidos às "
                        f"{hora_medicao:%H:%M} no aeroporto"
                        f"\nVento {observacao['direcao']} {formatar_numero(observacao.get('vento_nos'))}"
                        + (f" ({formatar_numero(observacao['rajada_nos'])})"
                           if observacao.get("rajada_nos") else "")
                        + " kn")
                else:
                    icone = tk.Label(grelha, image=imagem, bg=cor_fundo_coluna, pady=2)
                icone.configure(cursor="hand2")
                icone.indice_dia = coluna - 1
                icone.bind("<Enter>", lambda evento, texto=texto_dica:
                           mostrar_dica(evento, texto))
                icone.bind("<Leave>", esconder_dica)
                colocar(1, icone)

                celula_temperaturas = tk.Frame(grelha, bg=cor_fundo_coluna)
                conjunto_temperaturas = tk.Frame(celula_temperaturas, bg=cor_fundo_coluna)
                conjunto_temperaturas.pack()
                tk.Label(conjunto_temperaturas, text=f"{formatar_numero(dia['temp_max'])}°",
                         bg=cor_fundo_coluna, fg=COR_TEXTO,
                         font=(TIPO_LETRA, 10, "bold")).pack(side="left")
                tk.Label(conjunto_temperaturas, text=f"{formatar_numero(dia['temp_min'])}°",
                         bg=cor_fundo_coluna, fg=COR_TEXTO_APAGADO,
                         font=(TIPO_LETRA, 9)).pack(side="left", padx=(3, 0))
                colocar(2, celula_temperaturas)

                celula_vento = tk.Frame(grelha, bg=cor_fundo_coluna)
                conjunto_vento = tk.Frame(celula_vento, bg=cor_fundo_coluna)
                conjunto_vento.pack()
                # conjunto "vento (rajada)" centrado na coluna, como as temperaturas e a chuva
                tk.Label(conjunto_vento, text=formatar_numero(dia["vento_nos"]),
                         bg=cor_fundo_coluna, fg=cor_do_vento(dia["vento_nos"]),
                         font=(TIPO_LETRA, 10, "bold")).pack(side="left")
                tk.Label(conjunto_vento, text=f"({formatar_numero(dia['rajada_nos'])})",
                         bg=cor_fundo_coluna, fg=cor_do_vento(dia["rajada_nos"]),
                         font=(TIPO_LETRA, 9)).pack(side="left", padx=(2, 0))
                colocar(3, celula_vento)

                celula_chuva = tk.Frame(grelha, bg=cor_fundo_coluna)
                conjunto_chuva = tk.Frame(celula_chuva, bg=cor_fundo_coluna)
                conjunto_chuva.pack()
                tk.Label(conjunto_chuva, text=formatar_numero(dia["prob_chuva"], "%"),
                         bg=cor_fundo_coluna, fg=COR_AZUL, font=(TIPO_LETRA, 9)).pack(side="left")
                avisos_no_dia = avisos_do_dia(
                    (cache.get("avisos_ipma") or {}).get("avisos"), dia.get("data_iso") or "")
                if avisos_no_dia:
                    # "!" com a cor do aviso mais grave do dia (amarelo do IPMA = branco,
                    # para não se confundir com o fundo amarelo da secagem)
                    cor_aviso = {"red": COR_VERMELHO, "orange": COR_LARANJA}.get(
                        avisos_no_dia[0]["nivel"], COR_TEXTO)
                    sinal_aviso = tk.Label(conjunto_chuva, text="!", bg=cor_fundo_coluna,
                                           fg=cor_aviso, font=(TIPO_LETRA, 10, "bold"),
                                           cursor="hand2")
                    sinal_aviso.pack(side="left", padx=(3, 0))
                    texto_aviso = texto_dos_avisos(avisos_no_dia, dia["data_iso"])
                    sinal_aviso.bind("<Enter>", lambda evento, texto=texto_aviso:
                                     mostrar_dica(evento, texto))
                    sinal_aviso.bind("<Leave>", esconder_dica)
                colocar(4, celula_chuva)

        # tamanho fixo da área = maior das vistas (não salta ao mudar de vista)
        estado_vista["molduras"] = [grelha] + [construir_detalhe(area_vistas, dia) for dia in dias]
        janela.update_idletasks()
        largura_area = max(m.winfo_reqwidth() for m in estado_vista["molduras"])
        altura_area = max(m.winfo_reqheight() for m in estado_vista["molduras"])
        estado_vista["largura_area"] = largura_area
        area_vistas.configure(width=largura_area, height=altura_area)
        for moldura in estado_vista["molduras"]:
            moldura.posicao_x = (largura_area - moldura.winfo_reqwidth()) // 2
        dia_em_detalhe = estado_vista["dia_em_detalhe"]
        moldura_visivel = estado_vista["molduras"][0 if dia_em_detalhe is None else dia_em_detalhe + 1]
        moldura_visivel.place(x=moldura_visivel.posicao_x, y=0)
        atualizar_titulo()

        # sem rodapé visível: hora da última atualização e fontes aparecem ao passar o
        # rato sobre o título
        modelo = config["modelo_vento"].split("_")[0].upper()
        fontes = (("AccuWeather · " if dias_accuweather else "") + f"Open-Meteo {modelo}"
                  + (f" · {config['estacao_metar']}" if observacao else "") + " · IPMA")
        texto_info = (f"Atualizado {cache.get('atualizado_em', '—')}\nDados: {fontes}"
                      f"\nVersão {VERSAO_PROGRAMA}")
        estado_vista["texto_info"] = texto_info

        def mostrar_dica_do_titulo(evento):
            texto = texto_dica_do_titulo()
            if texto:
                mostrar_dica(evento, texto)
        estado_vista["titulo"].bind("<Enter>", mostrar_dica_do_titulo)
        estado_vista["titulo"].bind("<Leave>", esconder_dica)
        ligar_rato(janela)

    # --- pedidos às fontes (em segundo plano, para a janela não congelar)
    def pedir_previsoes():
        resultado = {"atualizado_em": datetime.datetime.now().strftime("%d/%m %H:%M"),
                     "local_do_pedido": config["nome_local"]}
        for fonte_previsao, funcao_obter in (("accuweather", obter_accuweather),
                                             ("open_meteo", obter_open_meteo)):
            inicio_pedido = datetime.datetime.now()
            try:
                resultado[fonte_previsao] = {"dias": funcao_obter(config)}
                segundos = (datetime.datetime.now() - inicio_pedido).total_seconds()
                registar(f"[previsão] {fonte_previsao}: ok, "
                         f"{len(resultado[fonte_previsao]['dias'])} dias em {segundos:.1f} s")
            except Exception as erro:
                if isinstance(erro, urllib.error.HTTPError):
                    mensagem_erro = f"erro HTTP {erro.code}"
                elif isinstance(erro, urllib.error.URLError):
                    mensagem_erro = "sem ligação à internet"
                else:
                    mensagem_erro = str(erro)
                registar(f"[previsão] {fonte_previsao}: falhou ({mensagem_erro}); fica a cache")
                # mantém os últimos dias recebidos dessa fonte
                resultado[fonte_previsao] = {"dias": dias_da_cache(cache, fonte_previsao),
                                             "erro": mensagem_erro}
        resultados_dos_pedidos.put(resultado)

    def pedir_avisos():
        local_do_pedido = config["nome_local"]
        try:
            avisos = obter_avisos_ipma(config)
            resultados_dos_pedidos.put({"avisos_ipma": {"avisos": avisos}, "local_do_pedido": local_do_pedido})
            registar(f"[avisos] IPMA: ok, {len(avisos)} aviso(s) ativo(s) em {config['area_aviso_ipma']}")
        except Exception as erro:
            registar(f"[avisos] IPMA falhou ({erro}); ficam os últimos")

    def pedir_observacao():
        threading.Thread(target=pedir_avisos, daemon=True).start()
        try:
            local_do_pedido = config["nome_local"]
            resultados_dos_pedidos.put({"observacao_aeroporto": {"medicao": obter_metar(config)},
                                        "local_do_pedido": local_do_pedido})
        except Exception as erro:
            registar(f"[aeroporto] medição falhou ({erro}); fica a última")

    def verificar_resultados():
        try:
            resultado = resultados_dos_pedidos.get_nowait()
            if "resultados_pesquisa" in resultado:
                mostrar_resultados_pesquisa(resultado)
                janela.after(100, verificar_resultados)
                return
            if resultado.pop("local_do_pedido", config["nome_local"]) != config["nome_local"]:
                janela.after(100, verificar_resultados)   # pedido feito antes de mudar de local
                return
            if resultado.get("atualizacao_instalada"):
                reiniciar_widget()
                janela.destroy()
                return
            if (resultado.get("open_meteo") or {}).get("erro"):
                # falhou (ex.: rede ainda não ligada no arranque): tenta de novo em 2 min
                janela.after(2 * 60 * 1000, lambda: pedir_atualizacao(manual=True))
            cache.update(resultado)
            cache["versao"] = VERSAO_CACHE
            gravar_json(CAMINHO_CACHE, cache)
            if estado_vista["escolha"] is None:   # não apagar o que se está a escrever
                desenhar()
        except queue.Empty:
            pass
        janela.after(500, verificar_resultados)

    def procurar_versao_nova_agora():
        def em_segundo_plano():
            if procurar_e_instalar_atualizacao():
                resultados_dos_pedidos.put({"atualizacao_instalada": True})
        threading.Thread(target=em_segundo_plano, daemon=True).start()

    def pedir_atualizacao(manual=False):
        threading.Thread(target=pedir_previsoes, daemon=True).start()
        threading.Thread(target=pedir_observacao, daemon=True).start()
        if manual:
            procurar_versao_nova_agora()  # "Atualizar agora" também procura versão nova do widget
        if not manual:
            janela.after(int(config["intervalo_minutos"]) * 60 * 1000, pedir_atualizacao)

    def verificar_atualizacao_periodica():
        def em_segundo_plano():
            if procurar_e_instalar_atualizacao():
                resultados_dos_pedidos.put({"atualizacao_instalada": True})
        threading.Thread(target=em_segundo_plano, daemon=True).start()
        janela.after(INTERVALO_VERIFICACAO_ATUALIZACAO_HORAS * 3600 * 1000,
                     verificar_atualizacao_periodica)

    def pedir_observacao_periodica():  # o aeroporto publica de 30 em 30 min
        threading.Thread(target=pedir_observacao, daemon=True).start()
        janela.after(15 * 60 * 1000, pedir_observacao_periodica)

    # --- primeira vez (sem localidade guardada): começa pela escolha da localidade
    configuracao_guardada = ler_json(CAMINHO_CONFIG, {})
    if not isinstance(configuracao_guardada, dict) or "nome_local" not in configuracao_guardada:
        estado_vista["escolha"] = {"distrito": None}
    elif "ja_escolheu_local" not in config:
        config["ja_escolheu_local"] = True   # quem já usava o widget pode voltar atrás

    # --- posição inicial: a guardada, se ainda estiver dentro do(s) ecrã(s)
    desenhar()
    janela.update_idletasks()
    largura_janela, altura_janela = janela.winfo_reqwidth(), janela.winfo_reqheight()
    try:  # área de todos os monitores (Windows)
        import ctypes
        medida_sistema = ctypes.windll.user32.GetSystemMetrics
        ecra_x, ecra_y = medida_sistema(76), medida_sistema(77)
        ecra_largura, ecra_altura = medida_sistema(78), medida_sistema(79)
    except Exception:
        ecra_x, ecra_y = 0, 0
        ecra_largura, ecra_altura = janela.winfo_screenwidth(), janela.winfo_screenheight()
    posicao_x, posicao_y = ecra_x + ecra_largura - largura_janela - 30, ecra_y + 40
    posicao_guardada = config.get("posicao")
    if isinstance(posicao_guardada, (list, tuple)) and len(posicao_guardada) == 2:
        guardada_x, guardada_y = posicao_guardada
        widget_fica_visivel = (
            ecra_x - largura_janela / 2 <= guardada_x <= ecra_x + ecra_largura - largura_janela / 2
            and ecra_y - 10 <= guardada_y <= ecra_y + ecra_altura - altura_janela / 2)
        if widget_fica_visivel:
            posicao_x, posicao_y = guardada_x, guardada_y
    janela.geometry(f"+{int(posicao_x)}+{int(posicao_y)}")

    pedir_atualizacao()
    janela.after(15 * 60 * 1000, pedir_observacao_periodica)
    janela.after(30 * 1000, verificar_atualizacao_periodica)  # 30 s após arrancar
    verificar_resultados()
    janela.mainloop()


# ---------------------------------------------------------------- dados dos ícones
# T-shirt 👕 a cores, igual à da app Seca Roupa no Android (Noto Emoji, Google,
# licença Apache 2.0). O Tk só desenha emojis a preto e branco, por isso vai como imagem.
TSHIRT_PNG = {
    16: "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACP0lEQVR42q2RT0hUURTGv+/e+8b7Zp6SG3UhRlAMlEGrFlFoizYJQRsXgS5qEQgtahnEKEHLJIh2rYLAaSOhbgJdFC1aRAsJNUiSwWIUHNPxvZn33j0tZsaMDIL6wYV7Dr/vcP8ATYrFosZfctA1AFAU0cNkWlhYtVfOHLn8ZIlDL958zvjGfRSCtRpOXT1/PLx1UuZefqjMDV88FrUybE2a/fLtkmftw46c7V8LDR4vCdrdFgwFm9KJm3mNfBBjuxotxlF0Z+hozysA4KMVacv75dvG2gdKKYbVvdRqwdeawfttIwBwuiNln40RpYSfy2rnnCRRdHc57Jpkfi68fu+sfdobl9PdGE4regLAoyCjGqeLHVAXggBSJ3HgQZW8Ln3/XXRDLW9iYXqlWmYmq4Mg64ENMRZiN2msVhgkgiDrMZPV0yvV8vImFhRG/dX5dY7NbPgVRHtTzrmK0gYERBFQRGOvDZxzFUR7UzMbfmV+nWMY9VcJEYIUPKv2Pj/n4s628JPSuj1NEiFJABAR0cbQpenOVs0/ce2t8jCSK0GECqQMFMRgJFfq9mMLgYbI758vAgh0tx9bjORKAwUxIEUBwOA4HAqiknpNSbN3GMKGg4KowXE4APgpT9CJUpqgksPCAAgqUUpjgq7VV/hHzMGirpUxzhFOkua9uf8CTvadPw5QJG0251nfIokTCBohgjCeQRRGSGsRD2Z+KYqLi5mgs2dIgRdE0j4I2pvWDqnXXBq/3v3ePTvczzr+Fz8ANRgHr1hUVTcAAAAASUVORK5CYII=",
    18: "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACoUlEQVR42rWUzUtUURjGn/ece++M80WOXxhhmKDUwkasoFzVptq0q6SyP6B1myIY29imdQs3QdgmQloE6iZrFZKSRBAJo2D5lTqSH+N17pzztLimOQqu+sFZned9OOd5X17gH16RGmXI9imnXOsAAEnpBuSGiHk+PBxtzJw5f/+Df3F85OtKyav9Dljl+IstmXMnjzy9lHg3NT768YaInyVVN0ARoZPNUomIBcDB2aW7ovRDT9ByoaUaBZ1Bk7MMJcBk8TQyjWl4sv7o6MnM98HZpZ4rIi8eA8hmqQQAJpYmUlNB1bOKWOx2UAwQbG1aQuzbXxWYXisqJURNLGKv1fnwxCgnElOe52KzUHjZ6C7fa65uXpWGN/6pJ5lCX1Ntoi2/vGIACESUAuApIl/UIIC0Z1CiwBAAaQEwXVWpc7/WPz8Yj91RKwGOjxZSbcHvfGAJiEAEAAH4RpB0LVKuwZYNTQShxhIIfueD0UKqbSXAcbV2PTowNOX355w6N52IatGOkAw7JoAhYCg73SMJ0Y6kE1Gdc+rcoSm/f+16dECDlMXR4vuNIq82uJvDKWXGI4lkaykoGgCqrP2mIpFU2PL7fqzbb32TWkYWzU287ikoAMCt5EJufqajq6mmk5BZ13XB8Hd7IMDwTma7mmo6c/MzHbiVXAjnSIQgJQesgpCBaRsPszwY0qJkbJyEACdWhRSIUG2Hwd6xMUcEhFI4FKUgAvaOjYUPAbBTVdnevv0MRg53CjW7Nf8Y/UVrbQ+zOUizz4iWan/MZYlb7qtz9gtt3JKEoBSOE3f3gKBkSW1p44caWUjei0QEkopqtXerGGscz4tgA5I/aN3sYWhuLq4QPVuyppW2dEwpFQMAa21BlPPTUfqLhf/pcn39Bv4HfwAAxTFQ4vV6mgAAAABJRU5ErkJggg==",
    20: "iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAYAAACNiR0NAAADCElEQVR42rWUzWucVRTGn+fe+847n4XWapJKNdpSwmjJVlEKkSK0K9Ei2LUKFbp1IYS0CC7cCirqP9BBghvtxnRAEF1ZbSFtF4FgOmFiJYGZTub9vI+LmdQ3pdEs9MCBy+E8P84599wLFEwSW5ItxgjAjJ3YbS3JStoVdjuHBcmQ9ABytdvuw6MvzX6+tDq7/uvqitz0XTgSw9+fmnpu6tkLZ45fn1/78TeS2Y728kg7ArYk+yaZLywsuBfevfjeNWfefj69f/LIsWfwWNWjgUECghGmgvzx45gpDdBuzt682vnzq5+/+OTTy2S2w6AkktR3q+vNoFz5rFyrnorjGCYZ4nqvlH/TMeawvU9LoZs2dHpS/tSh2PpSBWEYIhps/5BGwwtnp48sSyIB4OraxutBWP4yKAWHBv1+NhoZTWiFu9sWy/1AAHCinnG6liHOCUAegK81Gi5N0s00jt45c3RikeHX6dwHzfja6SdibG1nuTV8MH8BCCiEZjTnREDiWbwc5V7+YNXZ7/8I8dFy+IqJk+TOUhedXubywEACyFHhIIBURD8beRFGEgIYGKiXuXypi06cJHcMztfWb/Xs/OLmAVuv1xwk7+XTItRw5EWYl08h+Xq95hY3D9hbPTuP87V1i5bs9hvBL1uvvl+nIV4+HF/sJ+asda7i81wPyv17V2Wdo8/Ve7Kmt66shU9/u5Je6bxW/RgtWY6zSFIC8FO3O7GVmVVrTDnfC2gtc++jg85Pvzg5ucHxowApM+5B5yRrCERkY3wf/2aKyIYhcE6yIIXxiwIANAF5icMI4j5oBDCMRppmoQDzUJpcYEuSAkngHiBJkBS4wJYA7urG4D+2/w94aaelLHMkoX/oWaMPAGmWuaL2kRV6Z0thpeIAEqCHlAvIBGSQcoAeIMNKxcnZ0sN6V1wDADCy9+Lh8AaIk5VqzVrrQDNeVy/keYbh9kDxcHgzpLtX1OIRnzAAoN2WS2Y2Z1KfHjMeEzSmPAL6yBtsBCZYKd2+cXtubi7bx7ruaw33zP0LalKFGJin+poAAAAASUVORK5CYII=",
    24: "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAD2UlEQVR42r1WTWhcVRT+vnPfm5nMpKY/MTRtFaFYWrCCqMXi0kXFVrNyoIpSShddFNzpcsyqGzfuRUpLhU4oSCCWdDOLorZFEET8IxUKqbXTadK0yUtm3rv3czGZdjpOYxD0g8fj3Xfud8493zmHC/SBJNZqtUiSddYIABUZKjI+amurtsR6UJVc9/fTZ+qjOPrltp4QiGPnd+w+Xx9da++DwDpRAwBJTd64MRxx4O0BZAc+mSm++s2VX50UZu4hd8tkHLTmqPPZzhdf2Zt+tGvp6yY4nak18db27Y1uHgCIAKBarTqSHgAuzN46EkVxJS4Unykw4LWtHr/v3YO9A3de3uiaIIDlsAFXFoexfwQY3DA45oKNpSvJhxdmb42TPNXhLJfLnpVKxcbHx8PZ734ZHt42/Gl+oPhOlrbQaq54gMiZrHY7j+l6rJItiwAWfYH7twS+uXUZXgyCkMsXXBTn0FxOvmj80fjg3Zd2NyqVipEApmbrL8RxfLpQLD63ePeuB0CQBgACUDDhz6bhehIBIJ4ayLCt4NEM7FY7ANDgxo1uJUl+TNP0/YM7Rr4nzurZozsXvj22J94yf28xMzLqFSoAyBGITQCANBCpugTstpWyTU8MRp/9nN75/NrQfhsaQuPqXDw/syBfMFkQoHY0D2AAUgFLGbGU9SeXFIKAgslmFuSvzsXzQ0No2MIhzt9u6eTkXMmB9I4KhWLRSP6t3Iztp5ecJArFojkqgPSTcyV3u6WTC4c4b5Ds+Fjp1OXrybnJZCTO5/O2kiSXQgj3zRwg6bFNI8nMIYRwfyVJLuXzeZtMRuLL15Nzx8dKpyCZAdA4Gdxc/cjFa83TU7PhxL7N7rBAkm2RH8sPoG1D7tvsDk/NhhMXrzVPu7n6kXEytDuy05ngA66p2fouk34w5/Lee7E3Xw8PIOccg/fNQD5/cMfIb490O9iZNRQkVqSoWq26tEVq7eB7T6K0RVarVVeRIuhhwNallACEcrns45zWTd5BnJPK5bIHEFa58KgDAB+vvqPgcySd1uFHEki6KPhcN0dfBw+zZw6ro3qtGdw1KU0018/G8B/j/3UwMTFBAPDOYpAm6R9z1LaheWdxN0cHUd+K8IyCISgEkETo0aMjvZFBEmiGzLMvV9/FFlJtKA05kMhaKbzPEEIAVquKJMwMzkUuysWAhOz+gtYshG5M37xZCj56j8bXg8JuSE9SHBQUtTcxE7UIoeGi6KfMp9OR05kDo6NL63LQja+k/EB9aVOSJk/E1i7FNARfjIv3lkdK82+QzX+lfu+1Za2BWqvVosf9/wu6Ve6juo2CywAAAABJRU5ErkJggg==",
    28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEfElEQVR42s1WTWxUVRT+vvP+ZtpOARFqgaYUiSQYNBEILt0YozZEYjo7NxBZoi7YuCndsDFB3ZqwMi6YicICJUWD7AyBmoihRpFKAwJtDf1hpsybN+9+LmYKbZliS2LCl9zk5b57vi/3nHPPOcRjIIlFwFAE8n1wyBcN29cRL74mAMCV88TwhFDoc4UiDH1AH+BICiuBJBYK8pr9MwBsrLnvxSgU5Elq9gt+s8MkUwDpyb8mV3fn4t3Hb6x645tLt3bd/vWPYbdu82+IkzHAmbJhJ/4e2d65Y9sL77y66eL7XdODo/eii/t6ODXHlc8znc/PeddioVi0fD6fnh4dXROEbR844b2WgFuupzkc/cXQOn0TGati+r4DAaxq8aCaMJbrweGXge3hDMqJRoz4MqmWPu/t7p4sFApevq/PoeFmAkB/v2xggA4Avr1x603PCz9taWvbVq1UEFdiZT25k3ey+GHCx+7WcXT4sySASZfRT6UO7GgX9neVkYgWRBGjTAazpdLvaVr96O2uDWfmaxASQaogee03x49YEHzs+b7Fs7MpSYq0uXgNjoU4/0+I1NVgAGA+dq1OsHdDjNCAVAAlJ0lRS4uX1mrOJcnRmU3rj+TJFBIJAF9fH+9sCeyL1ra23vK9GUkSSXvg7YYrMibcTYjx2AMBrI0cng0cqmJdbGHiOZJszbWzXCqdnk3cwXc3r7/NVV9Nrdmzwfv+8CuZnem9uzUneCSbZpgDEBDwGlmfiqhpcTIsEJURqZd7xv/k58rQhVvp67Y1V46vln0OTbha1gOF5mJzT6ImIHZE7OpiXEKs7hky64FDE652texza64c29DejbOJdGxwIvSnE8pn3R2S1IyJi1azA6rD+QSmE2pwIvQT6djQ3o2zhn7Zgd7siavjpbOnptf5kblqlMlYEIaUk8MKIScXhCGjTMYic9VT0+v8q+Olswd6syfQLzMAGCBra1tt/7nR+PKZuCN0tXg4idNDIKc834ckLaM6yfN9gJxK4vSQq8XDZ+KO8NxofHltq+0fIGsPY90vwwBd98n7m3OrwgO9raXPerdUo5nYXTPzMi5NtVQiLUgQz6NzaaU9sudPj4Tx6XLbh/emq8dH92Wvz2ksqDSYV3S/u3HnJdAumNkKBV0Fcnve6nrucjNuexhsChIPXlIgiXRK8YSgU6oG1+KL2MKTVOdOpCQVBIGeVDAIArHBhUWtypYyqqb3fUC2cjlZ3Xbpt7wARx7YZSIKPpo/x6bvExLqNploAddybvh/4ekR9IUnTprH2T4iWCzWw5HIRTQzSQCXEUUSkkAzS+Si+VzLuiGNPs1WXEtp5mj0V+xSkV4QhtaooymkFFLa6CQP1tw+gFSSgjA0kd6S7l68ceVK3f+RxztxpTISRtGWIIp8gnDOQYsaCGkwMwhCEseoVirXIo935nM1n9qa4MfJydWVWbfHuXQnga2kOiSsAeE1OmxKYlLimIA/zbyhSnXmwr6enik8LeCyRn0AKAJ9fY+O8ZJYbIz5wH+P+v8CoIBx2P3zovsAAAAASUVORK5CYII=",
    32: "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAFiUlEQVR42rVXXWhkZxl+3vc7fzP53ZhuNsFtcSPIIlokCyKsbexFJcUVFFLolUWhImjVeuGF4iQWL7ywCvWqF7VeFSagC9taF7Z0cVv2osG6iF1sbZdouyE/JtkkO3Nmzvnex4szm7+dzc+mvvDBnG/mvM87z/sP7ENISoXU8SodqnSoUFGpKEgBKahUFONVhyrdeJWuQipJwWGlUqFWSbfzvp3mdndV0lUq1N0w5E7/GICIiBXPkGf+tTL8/D/Dh99/7S9Wt86/YaD7A6BzDfVVwZHubszO3xs3Vu4ffugL+NZJnH/qk73viYAtfQqAIsKdWEEbcG0B808zM8PmSo9dmJUv3xc2P9Pb19PTOzyM5MaSX3O67P3NVSmpuqzW3dVjR5LO49LZ14OhYOHGq7MLf3/pA55XX39RRN7bobu9AdUqnYj43127lgxFXT8UkR/E5fLRPPfodyk+nyzb9Xs/jgfKgeuVWn9qrh8Ays6jznvw+s0hO+lWcaysPRYkp7ucO92oue+d/3DxN9eba78WkbRapXv0UfHbXUAKW5Sf+8/c/aHT35bKHacb9RQ+z3zxHcQo8sJMCX9dUX6qdAODcZ0CYqGZyNu1XhwvQ75zoo7uwJgTVIAuCF1cSlCv3Xw98/bdM8cHrpBUAQiR7ZH60szs41Ec/SqMkr705ronoCIiAEAAToDcgFfnI1xejlDLi/fKDvhsT4aHjzbRHRIZN4OLRUBZ0tHpsma61Gw0f/SV+wZf2GBAADx/jck9weIvkjh8yszgs8xD5LboJwAFEDtiLROs5gIB0BUSXQGRmSDnHSPbuzB0qoq0kT2zkPf/5JufkFRGphlmi7Xf//hzyWOD/r9Wy02c6h1zmEVWwElxAMATMBYO3S35vRnLgXLWfUx/+Vb6Ythf/oaeGIEtN2XgjQV4hVFEZa+8VQEMQMbiWIvKvSqPiIrC+MYC/HJTBk6MwHRKxJecPnt5Hm6m5iR2oG1kK203Q7aeXeqoAQVDsQNnak4uz8OVnD47JeIVpIwOxC8vracXzq70qzd6FZKkhVGsrRi8KxERhFGsJE2F9EZ/dqVfl9bTC6MD8csgRTEBee6UZH2Jf/LKXGPu7GJvkKgg6ejQZtp414w1VQVI7huZpKrCjLVm2ng36ejQRAVnF3uDK3ONub7EP/ncKckwAblVBxQidvKV2hebCP7wtcG0/8zR2s+WGnIuCfCaC8PePMso+6SDJIMwFJ9lK2mOL/XFPHNuvvzzP84mixHyr18dK1+6haktrgwV6tWx8iWX1R6ZmtGxB4eOPR04yyFSMrMD029mgEgpcJY/OHTs6akZHXNZ7ZGrY+VLqBTg20vxZGHEO1+VNwGgQmr04XzggbvuqwQYqQYVUidF/ly0WComN/vB9lbZMuKJ6elwUsRI8LAtnQQnReyJ6elwJ3jbbohJscGJQ+PeJoMjIx6n5DZf7josIPoIkPfQ0daAiVv0ZUEZZEQSB4kDQStryYhZUN6q80AMWA4FcJjZTlo6DsbApuQfgQ9yHMKA/7/oXnl86DTcQ0fQ7nJqaqrwu7NYNZCDtIGtBUBVRYIiDzZ07ouB8fECX6NIVTdb20HaIABVRW4ab9W5LwY2R5gc0MBv7gkbU9werWiDfbq7ccFWSTo6nM9zZI0GvPdAMQARO93Ssg4QDQKHMI7FBQHW19ZxYAPGCxCsofEmV1d/qipjZnZSRPuiKFYXOKi6LaMvYObhc49ms4Hc50tM+bZ5e0WZTm/Vua/V7PYdsaIPfPv7x+u+cUI1GILxKATd0lpAKUIQq1CZN8uvl1z8/kODR/7dbhU7YCBT2i2n+5Uq6fbakmWflkhlAvLpieL34wAuXry47d3R0VFOtT7/YwKcnCg2n71U/w91+bDt44lpGgAAAABJRU5ErkJggg==",
}


ICONES_PNG = {
    "sol": {
        28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAGLUlEQVR42r2WT2gfxxXHP2929rf7++3qJ8myJMu1g22CA3GV0oriKJTYObUB95IgAuklORQSKIbeC7J77KWQBnLIxceCcC5N8aVQCVJkQ50SVFEqEor/NHIsK5J+f3Z3dmdnevg5chUrkQ+lA8M+ljfvO2/mzfd9hQOG9wiXEM7MCeP3hbWe7HE4nXo2JjyrC55LeBH8t8WTbwVamFOM3xdAE5mBbzdTexyHWg4AE3nAsjHhmVtw3wSs9gPy8ygWzwU8uxoQmZCXlgwrtwRTJdSqReFSCpdSqxamSrh7F15aMkQm5NnVgMVzgZ9Hef94QuqxrJgXjs4EgOZ2GvNppvjkwhVmvvcGt9c9oRulqds0dZswHOX2uufp777JJxeu8GmmuJ3GgB7EmJevg6q9YAg3PwyYDjW2F9H0LepbId59n0B+QVO3ceEozg+mlCMMtUYQ9Uu8P0N9K6TpW9hexHSouflhAOwBDb4yLoFibSbgcKgxeUSum3ibIoTEyRaT6Zv4+DOKfBOtR1EqweE4dPhFJtOfsdn5FTX3kCCmCjzKgESea5Pwh3V/eWlwp7Kb3eK5wTHaXoRRTZRLUHWKty0kShlpv8L25jKdjXWiodagULoZ7fEpRsZm2e58gHc9xGe4oIdTfSKXo1MDWM4v1SL4h4DzitWFwZ01fQtjU/AJtU/RYRuTa0zfcPIHswyNn0VFUwA4s0534wb/+niZKImImhZbdYhUF0tGpHvkkvFUr+DMnBW57GQ3u26vAcDdjYinkjZBfBTlR7BFQHz4OMen36Y1NI1S4B5WvBJwDrLuCndW3qN4cAcd1zjZpsjWWc93ODZuBs8nLTm/VAeXQHHiREhnuWTymfc5efgi6B1sleOqBq3RY0w9d5lWfIpO5jDGURgwxg/sEpL4CPHYDzGdjymzPipUJO1pnj7yG3T4I7aWr5KcCLlyyynOzAmREeKZiNrdwPmAsfR94vRVKlMwfPIiIRN8uWOxpaIqA2yp9thf7lhCJhg+eZHKFMTNV5lMruBcG+euc+z5BpERzsyJ+D+f00QmxFQJW31PXg9z7PDL5P0uyeQpRr8zT145lKhvJC0BnHc0Q8Xmv39N/sVnNFttNh9cg2yb0SkhCvuYqNK7dFUrYWjoEIkbpZ//nSprkEavY43HWs/Bw2OdJ4jOYrKPcOoW7eEx/GhAXm1RVopGhGatJ5wAKqvQeLz3hDpFmhpbH6EshNIKIgexvBBowdZHaDRb6KCBtTlKPJVVBArWeqL3XWztw28JpUBleQJACOrBmq9i7LNEczr1lFsQaoc4AQEvPZRvYM09LM8NjlQObmS29lhzb/D4pUQFglRCqB04OJ16vdtiTOWxxSYuqNHxyzg6VPkNxP+YqpYnABTECnVxnUBPEeghuuYaw9UOzUSIYocBxcbEoCCisE/Veo1G8ypJ+DuceoGw/ogs/weBVZSFpTLsO8vCElg18K3/glMvkOp3GY1/j2m9RpcMgI0Jr1hd8JjIc/d6ied5hA47xRsodxWRmIZ9hyy/T1BpKuOwRU1l3B47qDRZfp+GfQeRGOWusl38HHwNnKW4aTCRZ3XB76W2o8A/y4hDahjUFMqPoFRAYY+TF2/j3TQKcP/V3BwgaoVm/B6xvoNzA2pr8Dn3bIdnGobPH1Hb4+TtfAttUzQtjBtCSxtEgzL0+7OU1VmqekDeYbBOI7xBkiyDi8BbrO8QSA+kj9U91NfI++D2JC3Ep5j6FXSwTBSs42k9ZJgMW09h6lmi4AO8HNieFIAInsUlx1qvJglLkrLAqT5In9itU9pjNOUtKjtC7QzWWqy1lHWJscO05C1ye4oGn4P0capPUhYkYclar2ZxaVdUyeMSYyagDDX9qoFRTZKy4EH5J7wfZiz5CZUde0QQXhiK7/NF94+AZbzxIv1GTORykrCkUVlmbtbwSD7uapqHPzwzF2pWKotODUoySl/h3CrwW1K1Te23UbKFki2ELWLfAf8u3v2N0lcoydCpYaWyzFzYA7avLt0VvufPKcY3FJ12wOxywfJsjKkS8lqo7GCjoXY0A0+XjJ/+NWd5NqbdqdkYdywuuf2E8f9GCN8Fxp9MCMv/W+r/B6WjdV58Hx9MAAAAAElFTkSuQmCC",
        33: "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",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
    "parcial": {
        28: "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",
        33: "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",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
    "nublado": {
        28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEfklEQVR42u1WS2hcVRj+/nPv3Hs7mcljJqO1pVAaG0ifSFJEKkxaK1QRXbQpSNGq1AguurDoSp0K6kq3FtwIUrKoBLGlUqmapLT4SiJNidbYhgTtZDrvd2buvef8LiYTo6lJjNSFeOCDcxaH7398/3cO8F9f9E/vM3NtQ8R3NFJm1hadmZdNQF8lGxGRBEA38xycmRjJEZFzJ0pKXCNTF4d/Omaa5vMs5TqQSEul+ky56c3OTsjBQQhgEIlEgg8dOiRXnSEzCyKSn1+++m5zS+ClQj4H13EgNC3Q3Bx4PZEY30a07QAAteAOLezxijMcHh72dHV1OZ9eHN3iXdMwbttVF4qJwQIAAyR9Pr+nXMq/KCXShtfySdsZe3j39u/qxETE+kqyqgVIzgcDA5ZO+hGA2K46IIK2oDUim80oj2G8Z3kNEAlIkvjs0th5Je3niGgmEokIWkEJFQCc+uTLJ5p8je9UqnYbwDANDyn+0yQwwMxMBMVMTMTUHGjVMqnktxuC+oNnz56VtBxZLJbcFwg0Hi2WqwcN09JmYnG+Pj1DqUwBlmWCeZnxY+U0+Bs9pWJxX8+ju7/QlyKLJ7ORULDpBAD4fToAVvduXCc2bliLr0d/xPWpKLzeNX8gZWbUj0QAKybXlUra7trbqpSZNSGEnLgxdTAUbDoxW3WkUsy1fpGo2i6EELj/vg7EkxlE42lYpgHmWiM9hgeaEGBmxayUpukil82RUO5XiwjnBAJmRktL4GUFsONICCH0WtS10B1Xgoiwc0sbAs2NCLU2w3EkUpkcpn+9hYor0dDgFZrwCKFpKBXyx48++cjk6dOntXnCyAKB9Pef2aXrWkd51oViFqzUorJXqg7uCgWx/p67oZjn52t7RxsufTNWicaSUw1+3w2nUjn5wlOPnYtEImLeBOrDOTJ2bUemUD6XLcwWUrmySmZLnMqVOZW9DXJlTmZLnMgUOZEp1ZAuqlypKmdtt3R5ZPyh+WQiEVHfa/Uy7tn/eMfmzW0XG/3eHeWybUjFNCfzJbDY+mzHVd4Gy9SEtn50+Ju+/v4p7fDhPXKhtQkicm9M33q1qdEbiCfyVSIyiIhW5+sQ+XwVRGLn1q27Wru6KFZ3mTqhBGCQEDsKRVcpZg8xqC6Qv00IsMYMVyr755nYouaLObizs9W40HRypZJSMVYHBdd1XZ/PonQ6O3Th41OJgYEBfeHjXFcpX7k6djIYCu31eExPpVKRRABq4mMGL+nzvxeftGAwYNyMJn7p6/vw7XA4rHV3d8tFF3p7ez0ArI/OXDg2eTMTi6arHMs6HE1VOJ6Xy+JWzuWZjM2T0az9/bXp88eOv7YLgBkOR/S/fIDD4bA1NDSEvfsPtD/9zLMPeC2zJZPNFVtDobVCkIbbzCJqDxM7riy7jpsfH7vyw1tvvDIKoNzZ2StHRt5f+hfQE4kYAEwAHgAGAGvubC0Bcw4GACMcPmL19PRoK/5iMDMNDg5qExN+am8v8ITfT9HJySVHZF1mE7e3F7i7u1vV3er/9a+t3wDd09Q5AkzsfAAAAABJRU5ErkJggg==",
        33: "iVBORw0KGgoAAAANSUhEUgAAACEAAAAhCAYAAABX5MJvAAAFm0lEQVR42u2WW2yURRTH/2fm291vd9vutqWslHppCNa0AWMgFRpiuzFV1CYaDdUgiRqiEo1RojEmPmyrQeKDJgZiDOqDTybrJUYJEkQrIo0XFpFa7SporVSoW3rZspfvMnN86BYrbIFiQ0x0kpNvvszMmd+cc+acAf5v/6JGc6WImamgj4mIL+opYrGYiMfj8jQgEYuxuGgAU/39fYPz+n5JXXXw8LH5f42fHwj9E/MTEX/Y9c0VFZWh51jzjUrrsJAiLUh8PJJOP33TqquTsRiLjg4wAMzkJrpAAAGAP//6x1oI2ltSWlqdTo9Daw1BhJKyMuSyuROWYzVff21D7/S1XV1dRktLi5oOdEF+SyQSEgDlnfwWn+mvTqX+sGzLZtd12bYdPpFK2YbHqNSO+woAfPbZgap9Bw/PB4BoNOoSERcCefaWKCwURKTe79o/zyuN4wATM+hMXcwAMYN7BagGQggpZT9rjg86wy/eF43mp1xKs9hcEpELAO/s/HJ1IGDeS+B227ZBRDPq8Zl+uI4DBsMwPAgGgxgfG+22IW45+Ol76Y6OjnNDMLMgIg0AW7fGSxY1XLHVDJTek8nmkE6n2TRNEkRgLp4aGKynWYkZcCorq3wjw6nXbl+98v54nCWdD0Aikaiur69/QkjjNq/HqM1bts5k8zzwe0r2HTkKIoLHMIqD0N+IAIKW0oBSapw92dr21tZx41wAyeSRxtray972eIxLAcB2XC2lFOFQKSrLy7AgUolPuw8il7fg8Rh/i4jJXc90ras0QXNAqmAJgOIQzEwdHR2Ib99+SfWl1e96PMbCTM52BJEEQQAMdjWYGZF5YaxcVo9de/bDcT2nrCGEgCEl6DRXMWvlM/0yb+f6f67QQ8xcPKC+Y/Y2AO7RwaHNNQsjT05kLEcI8hSbqzXDNL3YvedrDA2PoqqyHJo1TmbySJ/MACD4fF4Gs2JmSGkY/kAQExPpO9ffeUM8Ho+fGRPMLIlIAUBqJN0TDpU2ZLN5DSI5Y9olwHFcEBF8Pi/ADMd1MTwyjkPfH8HvQydQXlEBALBte9Syck9tuLttWyzGorOTNBVLxQcO9C4OhAJtkarIM0LKEuUqPts1ZDBEYVhrLoARDEOyYUj6MtH7R6LnpzdDodK+8dzYB4/f2z44BQAAxvQyvHz5g3Lw+MimsrLgw6bfG0inc1COOxnjfPbqrE8PQmY4eQUphVq1YklZ7WWRHZcvjOwCgHg8LtvbJ619CuKttyDa20kd/vXYlupI+UOp0QwyWUuREPIfPjjIcRVsFyZIvtC6bt2KpvXrrfZo1J0+yShcRbVz957GcLj8oaGRjKuVkiSEZM1z8dgRExNZGIZn0c1NLTUbo9HklNunW0IA0PMil1xnmj4eHctDkKC5AChAgEhDKSWsXM5bbM6pPGFZFisN0prBk/EyVxDa9AfoZCb7y8svbTva3NxsTNWg6aVcAxD79n7VPTY2rokEuUpprRlaM1ThO1tRmuEqpZmhvT5DJH/8advAQM/42rVrqWhmX/3II76dW7bgk70HNi9vvGbj6OgEbNvWRODJLACeNOts3s8sTH+AgkE/enu+e2NV45LHli1rsxOJ7bnT8/mUWrF0aav/0KGPzB2ffPHolYuv3OAP+KukNOC6LqSUkFKe1/ZaT6ZzK59H3rIOJ3/offXWm1per6trspPJ7iwAdbYaJ+vqmgLJZDdfv/qOxXfdvW5ZebisamhoaDQULi8Ph0Ih23Zm3HzKr7Zjn9TMucGB3359/tlN3w4P/3ysrq6JksnuHAD3fA4iW1vXBQGUAAgUpLTwX1LozyQl0yQ4KZWlbW0PBM71jCzmZVqzZo2or6+X/YBAfz+y2QqqqQEymcxZoyIYDPJRAIGRMvb5jqltCxYodHbO3VX7v/1n2p/yifQXqT3NUgAAAABJRU5ErkJggg==",
        44: "iVBORw0KGgoAAAANSUhEUgAAACwAAAAsCAYAAAAehFoBAAAIE0lEQVR42u1YWWxV1xVd+9zhjR54trGJHEIJISaEiASnDElIkBpoQpSoqLwmrRSR0EIqVEWq1ClS6ryf9qNSP9qqEWmkDvkhlzadFIghYCMwszOBEwo0xDbCBWO/ye/53XuG3Y9nJ9TBYBNC88GWtnTveUfnrLfvunute4DrcT2uxzUN+rw3YGa6YB8mIv5CVqKlhYXHbI0d9zzPYmbxhQLred7HQN9++1R157HeOw4cPTX/aE8mcbE5/1dKeJ5nJZNJ3b6v65ZoPPacMeYhZq4v70TnhSXe9POlny9d3PTe6NzJrC+uMl9FMpnU2zuOPBKORQ85rrtGKVXvBz5834dSqtaxncfdqHtg596j30omk9rzPAvM1NLSIkb4fm0qPMJL3nGga45rO28RUcj3A0nENoEIABhgZtaO7diWbbEM5JL2ra8eTKVS5sK12tra7Pb2djN2/KoC9jy2kknSrbvfeb2ysurhfC4nSZAD/vSOhlnFY3F7qFDYv+LeOxa3tr4Ti9VOqTLky6V3ze4fS6+rDZgOHz5sNzc3y23bOm8wYfsjgG1mJrr06gzAsOFdQohbQFQDIBCCusmythbzgy8++uB9PWNB02ftsYKIGcDhw4edcwX7Sdd1Xy4NFwyREHwJHo7+Fo1GIaWEVhpEBNuxEQpF4JeKg8VC8buPLV/oXQiarpSvnZ2dVnNzswQgNm/p+H44HP4OgJlgYzHzx+pA45T2AtAaAIFBIyMMQNuO4zi2g0JxaOXXli/eMgranizYtrY2m4gUALNxo1fVOOumP1Ynah9Lp9PIDxXAzAiFXAgSYExI1Mb2YyKQKJVKGmGy2OC3e/f2zFm8+MYSmGkygGn16tVi2bJlqre3d2FdXf06InzFdZ3pUmkVyBtELl8UH50+i1O9Z0EguK6DK9VhAqzC0JCJxuM3ncn2LiWa3up5bNkT5eoLL7RbqdQyTmfzP4vHIj+0LcsCAKm0AcgOuS4apoYxbWoCM6dPQ8ehoxgqDiMccq8YNDMMQKSlvhVAa11dO01IOF566SU7lVqmBwYzv6uujP9Ea6aSL9WwL1kbFsYYKG3g+xLDvkRdTTUeXNqMcMhGcbgEbQy0NjCmnFpPNDUppUgZmZmw0m3cuNFZv369/Pep7mcSU6qeKpYCqY0hBmwAxMwwzGD+hLHDpQCRSAj3NN8OKQNIKaGUgh9I+EH5+hPwerxkBpDP5yQr7AKA9vZ2Y1+OCslk0rS0/GJqbe3U5wOl2Ri2iIiYL/2gh0sBGqbW4MZpdTj6r1NITKmG41gAA4GUCKSCIIIbciGIwP/TOtgwoKorq93M4PlfP/2NFd0T6hIntp5wPc9T7x794KuV8fC0XKGkici6HNgR/sGXCrfPuRnTGmrRUFcDxylvV/IDDGZyONXTh94z50Ak4LqOYWYDQNi2I+LxuJsePP9aD2V/NCL7Big/1ot42RYxd+5cmv3wbB8ATnzYcycANoaZJtG5pVSoqqxAbaIaSmuM/lHXdTGluhI339SIM2fPY8+Bd1H0laioqBBKShjW3blM9lfffmLFLwEgBSag3NppPHsIAMeOnbwnUVt7v7CspyLh0M0lX4LExCETqMxtZozVaQYDDIRc12ijxNad+18bSBe32679YU6e7fjBk08WLiKMn6qsDQDbdx+cmc4W/5Yr+myYOVeU3J8u8EC2yOczhauWA5kinxsc0oWS5KFi8H5r659ilzP41oUTNmzYYB5Yvrzpzjvm76ysjHw5lx/mYinQSioiIjIfvxlXyZICICIa9gOdqIxM1aKuqqa64o1Vq1a5a9eulZc08F1dXfTAmjWhmV9q+n0sHm7sH8gHDBCYbIDIGAYbwBi+6klElC1KjsVjK/ft21f97LN71HiVEWUqtNmpVEql1n/voZqaxKKBgbwCyGUGzEif/VzTMJVKARHohke//sR0YLP2PO+iGmEDwNy5/QIAampq7yMBNsaA6Np92Ja7B8MYI9gI+1K8swGgr6+PRt7qCm0AU+bCtQNsDBzX5WHf79/0yivnALhdXV1yXMAnR24GM7mPbmTQNa0wAcawjkTDds/p0zs7Ot78zyOPrLNTqVQwLoffe21QAwjt2PL69nQ661uWTVpr/ry5y8zQSmvXde2BgWzhr3/+y2/q6+udSCStxuu9o1wR99+/Orpr12azvf3g8wuX3P3j/nNpXVZKEkTlecwYUTqiz9LMyj6JGYCJRKK2Yebdu9vXf3PVyk1LljyKvXv/URiV4vEAE3CbM29eInbkyB5nZ8fbqVubmp6xLBvDxSKUVmX+2Da01jDGGJq8tyUSZb0TloVQKAzXdZHJZHradmx7ft2ax/9526JF9P7+/XkAl61wmR6NjaHZ0Wjs+PHjePHlTSsWLVn8dDQWm09ECQIglcwJEvFYPC7KPJ84bGMMpJRgNjDG5GSgTvb2dr/xwk+f8w52tPU23X03HTuUHgJOyvGqezEvYaGx0Z0drY8dP95pAISXr3yi8a6FCxpIa/HOW539s5vm1MycNatWSjlhsJaw4AeBzqYH8gxSHxz74PzfX/1DH4AsAGvevHvVkSN7CiOVNZM9+bGAWfaCBTPCeaSd452dGFmEADgjX7lmkscEPMbIUEPDLJoxY6bu7h4o9fV1yjHrTvqoisod5DarsbHSSiQqhFIBDdhprvbjoqqqkgBAazVhTliWzVk7x1bG4XRkyPRlsxonT46C5HEd2SSPqugS8+gKvM7Y6y/m4fb1uB7X45P4L3KvfglxeRVdAAAAAElFTkSuQmCC",
        55: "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",
        66: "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",
        88: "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",
    },
    "aguaceiros": {
        28: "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",
        33: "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",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
    "chuva": {
        28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEtklEQVR42s1Wa2xTVRz//c/t7S3Qdg/mgGziRMVM4qs1BEFsIswsAfwAoYrGkPiAmDAT8APBBG+vMajx8WURHSGA79jGFy/5gMIwOh6d4odB8BHN6LawR9e1uK67956/H9oupdS5DU08yck553/P/f/+7/8B/s+DmYmZ6T8HCofDCjOLImBlKuCOCWgliMgGgM2b35hW56tWiSgJwM6DExH/K4A5MHnw2OnlleUznwH4LsmsfX/2t07LNCPNH7W8Q0TpyYA6xjMjEdmHj0dfrKqq3q4oAplMBgRAURw1M9zuezet2xBc7rtvNYBL0WjUkUqlGAD6+vo4GAzaEwYMh1kJBsmOHGhdX109Z3tyKGFLlkyAYICAYU4lh6zKqusW3TC37j0iagAgi/noOgvDoCvodPUlXaxatUrZufMT15rHH/nR7XbfODKSZgIpXPQjg23NNU2JdXZuqaisSCmKMs+y7bg05ZmHHlx4IuuVrFtKAuq6LgzDkADwvP6mb+myB9pZSi4lWIGfWdNc5NQ0EGWvjY5mYJlm28WLsWefenRFtJAvFYY6EfGO5ndnLqiv3wjGakVRfFLaGONUEhEAWAIkmfM2YOHxlImRTHqoK9a17OnHVrbnNXXkNRNCyJ27v7i1pq5mv8fjnZ9ODyMzMjIuVgGmIEAU0gYHB0yPt7zM6/W85ff7l4ZC2TQaCxqfz6eWVXn3uKZNn9/f15sBkUpE4hrqhZpIDLJQHAtXBjfcbmylH3SdhSOvqvFai9/hcC6OD/RLgLScraY8skEFVlVVaJo6GwBCoSvToooZsGwbhGsvlwxmIQTS6WHzl/MXuvJkR87tdLrt5IXauXVJTdPcpmnaRKTkogkgmgwSAGbJbFZUVDpjsc5De1tePa/ruoOILEFErOu6cuizvX/0dHW/7nS6BJFQLMuSlmlJy7Z5bD+BaVomSwa5PWXOS5d6zn/15edb/X4/h0Ih+4q0uLmxUfv1yBHthVfebqq5/oZNqqrOFkKBaY7Coar/HK05l0tpwzTNeCqZOBT5eM/Lp04c/T0QCFitra1WceJTbe0iVyx2kuvvXHLT/csa7tCcmmegvz9eXlFWLoSi2rZEUfQDABQFsG0phRAwLTP509nohZPfHPwZgB0IBMw8WMngamxs1AC4AKgAnACm51YnAO1vZv6bK78PBNa7dF0XpaK3VL2icCQijg7OE7s23mOGw2Glo6NjXJuewwIRMYKjU+mRY6UOALad4SVNh1kr7gKlzltP893b2nhWXugJt6e1YVaIyH7iCK8ZGJI75pwS9YXaGwXVX2cWBpHceJxvGUxhvyIRAAA9BDJKVA9RqodFgpArPuR58cuI9PQKr1EgCIj4uW/Zv+U7XgcAIYAX72ZPdze+HvgTtbGe8UvUVRpmmRPH02zjMnqlhVMIgdcuYOW2DvCTR3lWwsSn1gjeB4BgBGKGE7J3EAnEMawKJAAmIwSGMcnyVNnEXmxgFQD8Ldm1YR/veriNuWEfvwQA/miWjibW5ug8PWd3msIjiineTMn8qb07214Sl/FB8hxmIIUwALQfyNLRTJmeMTDiqb58aTxpiwWc+N3JDJ1F4Bg7UJQaEx1/AQvmb82GLJV7AAAAAElFTkSuQmCC",
        33: "iVBORw0KGgoAAAANSUhEUgAAACEAAAAhCAYAAABX5MJvAAAFkUlEQVR42u1XW2yURRT+zn/p9rLsduluK1iDQrHYGgnBADXChnoJAfFB2ZUHL0F50geQGtEQ3W40qElNH0gUHlAwQsIWQakBAbWtcjEkiKCAQBCKBtput/e9/v/M8WF3SyHdsi2VJ08yyT+Zf+Z85zLfOQP8L2MUZiZmVgIBVplZAZjutHI1w5p6O2dr2fzk8/kUIpIARH3954Xls2ZO13TVFo6EO9atWnmOiBLMSY8QEY8WBGUDwO/3y7pNm5xzZrvf0rWc50Bcqmk6jERCkEJ/hsPRjY8/8uAnACQz02iBKNkA2LbzuxlzH154yG531EgpSuOxOMLhAWkYhgpQpcvl2vDD0VNfv+rzWQGQz8cK8+CgMYNIb161ylfoumvSV7m5eeXBYHsiFouxkBJCSMUUApFwWHYGOxJFzpKlSxYs2UBE0u8nSTQ4mJkpEMicNxlRNjU1adXV1eaOxqZ199437f3uUMhQVEXHMI5mMBORsFhytRPHj1XbcgpOFLic04hMisWibS88u/iftGGUzBy+ZWIGAgE1GAwyMyu5ufnLwuEwM7NimiKTKcTMKiPG06aXf0mKoumaXgwAdhv3HTh86mR0YGAzEW29DuY6EBoOgNfrFQDwzvoNVXPmVu3TdM0uTJORsiOTSyUzcvQcAAzDMJLxVlVYLBboeg56ukO7Wvb99KLVOhCtra3lNBBtOABf7Px+qcPhWEuEWVKKvEQ8AdCtbxIBiEajDAIIScBCCDYShmSwLCpyPjNv4TzheWr+8srKSgWAuMETaQBbAwdqSiZNqmOWiMWiYObx5Dwjv8CqXzx/7unXXl7WmNappWKkEJGo37ityu4orAuHB6QQJhNIGSkEY2FdKZmtNtsyAI0ul4sGw9Hc3KwAkPbCiSs0PQfRSK8khTSAx5f6ATINg8C4BwAFg8HrOZGaEEgpS8QTLJiJBP8HBQgsJXPcMLoB4PRQT6QmnIjHg5IZwjR5HKMwKFJKSGZqv9r2IwBG8xCeqEx5ovXyX984ipxeycwsBBMpNOjI7ErN8OYn+cycYLPrbdeunvxsS/3OsrIyi9+/MDFI216vV7jdbssH765uvHL50nar1aaDFDKFKQ3TFKYQ0hQi+T3aIYQEiAqsNj0U6jx/4NvGVy719PTZ7XaZtm6oaWpFRUXemTNnCt6r21xTMnnyCj0nx6mqGoQwwczQNT3LVOXk8QSYpgkjnujs7e3es33rpx//duzQlSlT3GZra0ssE2NqRUXleaHQOcyeVz29asFjsyZMsJf09/X0GImE4SgqKpamBJOkW1xFZpDUVJX7evquHjt6+I/jv+y/CEBOmeI2Wltb4kNiPGyQ1YeeeCL31MGDBEAOqbbpOY3uVib1VLjdcAGxlpYWM9sqSh6PRwGgduTnK8WRidTff1ZGS0ooHolkBcLpcFB/PC6LIxEJQDQ0NEiMmXh4DI0sj2Pz60k1Iq83GYveOMrPJ2vMTc3JTQp9PlYAYPXPPHXNEX4TAHzMypg6K5+PlQYviZVNXBpWtB3dAyhNEtuQEDITiDgNNg3I18S5A3Hs6uuHO1kWMAYQzOSvBS/ay5b2duzuN2FrCyaVN6dBMisg4poj/PbUqbgbADwNUPx+kr9ew5aIipntXYgDQHFw5FxQMjYGBAT/hhrqgrMtBPT0ogMpFJ4Aq34i+dJeXt0bwfqOCKJDt3f1wtnWDXT14hoAdJwe+UZleHcQg5mOE0Ue+Iif1GKo+H0N9gBAcSW4wUti8XZeEjZRH++FkBKFAILp3cE2LM8D5ne0YT8AtPghxvb4SbVeZ9fSBQAXbl4e6IMlLAGjDz16HvoBpgZPklfO+6kTwO4bjLot8bHiydCuV3zIj86o4/tTiXRDwib33MF36h1WNgyP+EbmgGzkX88TIlXXp5/NAAAAAElFTkSuQmCC",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
    "trovoada": {
        28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAE6ElEQVR42rVWf2jUZRj/PO/3e9/v3W3T23ZT1jZuW8OcJ5jNJH9xCUk5ECO6gwT7w0hKQkGbIhXfnSIZapgliREWCa1bkCIZZdYsEF2LGWwnurRNzcy53c7dbnf3/X7fpz9ukzE3m8oeeHnhfR+ez/M+z/N5nweYuJBhGMIwDAFmwmRKJBJRxjrjyQAeYZTe2v6Rz9h9cMaaurq84XvDMMT92KP/AyMi3r7n0KtOl/M1yfwYmDUSyg0p5bGrXVd37N+15bphGCIcDsuJAKrjXQSDEYWIUL/rk4NTPJ41mXQatm0CDAigzOVyryspe6R249bdy+vrN10A/JrfD7u9vZ38fj+HQiEJgCcEGIlElFAoZG/Ztm/TlKn5a+J9vRlmqHciYppIpwZNd05eea5n6pdEVAMgM9rOWC+nsZQAiKamc7lLnlvepul6sWmaIECMEXJb03WlL9az06nnDAhFVDDLXoZsbm4/ffzE4cMDo0FpPI9Wv14XKPdVNdm2zUTj55qZWdddpKgKmAEigCUjk0lf6OuLr/9w5+YfRtql0WCvbNhWPa2ooE5KfoaISpklsmbuWV42j8qXpumqlNLq7bn17IE97/w0bF8dCbZ2o7HY48k/pqqaJ51OwbKs/4Uakrt4OpgcMHXd5XA6nXsDgcD84RwTAGJmzJu3wrVw2ZIWtzunOjWYzIDIca9QToRxzMxCCPrn7ytPNRz64KxhGEI1DIOISAZXr3+CBFUnEgkpBDSWD/dhEAFSglUHiIGCu2hhStNt2zZs24acIJgyVLdSjkE4gIkEUqnMYOfVjk4AqK+vZzUcDjMAcT76R1tBgfdfXXdON03TIoIyFHLO7jTCewYzIZ4iMAMunaEqDM6iMpgYYMudm6fFu2Nfnf3x+MVAwFCJyFKyv0pQ/HLy+0Rpxcx4Tm7eChJC2JZFnLVAUkqW0oaUEswSts1EZGHZ3H7MrhzkvttALEEQgklKkBCCHFl+njpz8tv1xcVFyZaWr6071RWNRrmqqko78+uJtsJpJRc13VXO4HwppWrZVoqIHCAiMEgIUKxfIrgghtDKPq6cYtOR026yWRBnnUpbpnmpt+fmgUjDF1tjN7t6uru7LQDyLuL7fAFnV9cpBlA4d8GyKs2h59zujw8UFBZ6AUXVVRIZkxMrFolFm1ZpmxW3Io5+F//87c9wpMRLWqxfDmRSycS51t+6kI7fQGkp4dq1DAB73EKoqalx+Hw+JwBtaLmGdh2ANqsIufbvz7fyX6t48OwLV/yP5peNKEA9q+tzzgoGtbG+znF5NtznwgCC0SgZQSizQ42Z2InavZ4y9wY2bXReTu6ocMp3m01PXrL7Zqqp8+nbAHCvVkUTa8KGIArLjsalCysrXE3ISAiGw7Jkt+pUpGVz+np3urZ85c/t0jAEPQwgc1ano3Gxt7JIbVW8zhIkLCAlGSoRchRE2xLr/C+f/njYsQfu+MOAROBT++ZXTJ+u1NpxO8UqKqrLtDqRp2pdHck95aub32QOKkSN9qQMVX9+Omctty7hWw01RwE4mIPKJAxTIOaACsMQ1jdzogNHHr/0UqDYmz3HJExvRrbjX9o/48lMw8xE48aquUOO3NfUpk5Y0599hVe3X7x4zXoj+P7lVo5AIcLk5A0AWoxi9/n3fEsf5GUPJMZQWB8mZ/8Be8VlAW96qH4AAAAASUVORK5CYII=",
        33: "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",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
    "nevoeiro": {
        28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEOUlEQVR42s1WTWhcVRg93733ZX5eppkmGS2V2qIo1VSKghih1E6rUlp10UUU6saKFLvQlehuXsCNUAuuFHThqos3FNGioViZsRgJlXZh2xiUStUGtZ1kkslkmnn353ORTJqMmYwpVP3g8u7i8Z3vHO459wJrqFyOBTMLZibczloJJAxDeVuAmVk09mcvXN00+uvEtrGx8d6brHNiLf2oHRgRucLIaL/v+29bZ/rZsS+EmARoaHKy8ta+7ParuRyLIAADABHxaj1bTheGoSQi99XIxd2xeLxIQuyp1yO/Xq+jHkXdsUTiYGpd4szXZ3/aFARgIuIGWKFQUK3kphbMqFiE9LyxxA1El+KJ5KYbtZomQQoAgcEMjtav74lNlcufPLXjoQNnzv+YAYCdj9x/fWmfZsa0ElgeEANEdqhw/snOrq4vZyrThgQpNIlFRI4dWxBfJCG2gCGkVFeYORzXpWMvZbNzzaDUDEZEHIah9Dfc9yxZHFEdak99bg4Aib+NxwwiQiweh9YaYIZSHpK+j6npqRFIte+70yemgyBYlFs1nTY+cWr4Dk/G8jEvvjPiOqozVZBY5WwxEOkZ1xie6nWuzlZ1d0+mf3Ki9O7g4OChvr4+CcAuY9g4keHn35zo7uk9UJ4oRQwoIhK3YCVWUrJ1bjYy0T0Hn8uWGuqpBjsich+Hp+8y1j5Tun7dMTuvnW1WK+ecYIbvnNcDoBQEAQHgZdOLmNdhjJVaazLG4laXNoZBwhqtr3WJ+G8AEAQBL5O0kRib+3YMd6ZS/dVKpQ5BCmAABGoXY0TMAMCOiQjp9b2qPFF649DzTx8Nw1AODAzYZYcGCDA4SO7D418crs3ODiX8zo1aRyCihkQt9eV5i4BAEFLCGo1S6dqxV17YezSXYzEwQHZVW7zz0fGNmXWZw8a6x63RhgBFgnqcYwY34RItUOc5IWRNSPmDNjp89cX9wysZf8VIW1kxWpxw6WoVV636/OtFzXKOj1d6ZULtdc5JrTXJNbjQOsDzPPaU0DVEQ5vT6XJLWZnnPfnL+MSbzMyab63MwvfKeOm1XC4nGn1bMvz+8h93ppOx/ZExCuw0GA5SLgRTW44QUkIppRNSn8xkMjOrhneLmOo4dw78c/xS238fBDC6sN+WTqdiSql7N2z4s931JAHQhcu/b5dEI4JIOeY1Z1wURVjXlcb09PT7Dz9w9xFmlkRk1QrvF8rn87xl62Nlz8O3zEhZa4BVMImIGUw0f2G5BSY2iurCWT0KAPl8/j+0ReNqKp4dPZBM+i/XalUGIIH5oam9oC6Z9Gm2VvvgiUe3niwWi3LXrl32pgDzrBeztFgsCgBOG7Pb70ztM8ZCSvGPbyfrLPzOFCqVyigRfVYoFJa+3pZ5UAFANps1AFC+Ova6R/I9rTUBgNFRW0TldTAAVGtTPHzq08tL+/0v6i9Av6MjB/6l5wAAAABJRU5ErkJggg==",
        33: "iVBORw0KGgoAAAANSUhEUgAAACEAAAAhCAYAAABX5MJvAAAFAklEQVR42tVXTWhcVRT+zr1v5mWSTH6aSG2sKbppgmCl7aKloIlUoyBUEQZctIiLooigmyqCTIZ2I7jqQkkXVVfCiwpWaYpFJ7W2pTWh2oS2GrCW1v5N8z+Tee/Nvee4mEyJ+WsyrcVeOFy4vHfP98457zvfAe7H5XmeTqfFERGdTqcdEdEQoXviXERIFnGWTIoq925aKgAiEgA4MXChTYM6BLIaRMNgOfLR7l0Huru7bVJEpYj4roMoATh65ky9spWfuq67zXEiYGYoRRARBH7wS3Z89NWtT64/KyKKiHj6PQCQOwIhItTZCerouOQGavKH+hUNm0eGb1ohCIGKt4ugpqbW8f381dAvbFbhjb/b29ttybknotHdjUQiYcsC0dXVFdm5c6c5fOzM+w0ND+wZvnkjJKWis68Q5rCufkV0fHz062e2PP7y4OBgVK9c6bY0NuZoOj2lCC0LRDKddlLt7QYAen46PeS6FY8Gvg8iLFCAJCISAvK9ItVKSsdBMqa102eCcH/HU0/8OLO2bgsimUyqVCrFnufp+KqWdjbmICARERFMJ3qe3IGIUFlVjUIhBFuG0grRqAtmRi6b3fvC0xveBlACIguCKIXtq0PHd8RisffYcqtlK5Cl/EkCALYYFhAV65ZBhIbGRmckc2PPtmc3feB5np5ZI2o2ERERdx88/k5tXf3n1nJrEAQwxpK1Fua2xjCWtbGsLDMZy4qZHWuMHs5kLAPvfvndsTWJRMImk0k1B0QymVSJRMJ6h482E+TD8dFRzk9NWcuMEgBbhhlrYZkpCAsSdWMRK9wGAG1tbXNBlA6Nb7dG3VgkCApsmbUt0/l8xsUVn51EZ/aBKVjXWCuGDehutAQBUCwO8vO+Ci3/CgCZTEbmgOjtbWMAICVHpnI5EhawMM+um7LaDqRQXV0TzU5OnKzC2IlS6uekI5Ui9jxPb39x69kpf2pvVbzWscyqYKw11hpzazfGGLu42aIVjLXWMsVi1dFcLne5YAs7is47F+MJoWQSlOqE7Pvi0G7tOG9FnEgNKQVmC6X0gjQx59sBCDPCMMgT0Td+LrfrzddeulTioKUwJgGQTz779qFIRcUmYwsNInydLZojjqo0duFGqbQCGxsoR08p0hlLfPqNV57/ayYJLlk7eIOD0bulRfr6+iIzeeF/uWg+7XBBpKJ2srDR931tYMq/3QAV1RXwc2G+eVXdqYUe+xdP9PZCAzC4MrKvvmnF9jGtofWdRdFaRuODMVy8Mvz6mqaGLhFxiMgsCCKTme5Awsevj/kbctmssHBEQZXFWgxAEXE+HwsLlofS6bTT39+/vLuSIuqe18TMdg5AiEh+O3d5bV19fO3ExKQQgcpzUiSX6ngcY6Njf65rbR6YKXCcxYRB3/nzjSJ2wI1VRWqVAyojK1TkLogInEgE2tE4NTDUTES3iGteUdPf368BoKLiYdeX3P6o667zA58JpJbVMooCpxQNjkSjqhAGf/hOzY4tLY1ZFGWW4L8emIpKuLgvNDw5szni55PnNlbG44/lchMCAgmTErG81GZKpLiyOqZy2akhIjo+fTi9ERbsHSUAB9J9jfHKWKapaTXCMCw2K8KyqlEE0I7GxPg4RrL5R57b1HJxhriddxhySghFhHp6eiYLkdUfX7t2dX0QBExY/i/KAnFdl8Iw+F1VIzPDsQD32+hfmsDvxDzP00v1+Q+epK6yyKlCWgAAAABJRU5ErkJggg==",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
    "neve": {
        28: "iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEoklEQVR42r1WW2xUVRRd+9zHvFpKp1B5WYrhZUuQgIlNJJlgglbjl7Ffxg9j4ocJCeiHCh8j4YP4pR8SCSESFEMCxhgTIwkR5K/SlodOgyVgCxaInTLTzqNz79x77vKjM4Bl2lJsPMnKOcld95y991n77A38z0MehURSAKgH+AQQiAjn3SKSaoZvxlz3M2c7TESCLVu2WGfOnOk0bfs5IaJkMDA4OPiTiNyscubNs4GBwU2u5/VwyvB8P5vNju+sekpSksmkqoR/7oeRlPPnL68rOe4ISU44Ze8eSmWv7GmS5O3b6fdr3fmcwk3S7OrqMkZGx34gyXzRcQulMgsT7iRKZeaLjnZc3y+WXPf48e/W9vb2Rq9cudJ6trd30RSxyYx3SNIUEX/Xrt3L7ZD9YqHkMSAt0Q9eEwGBcsoeLcs0tndu/9EwjLBS0rRMUCwUnf5iaeJLEflKRBAEgVQVbU4NhYj4fwwNrQor623DtELlcplKlExmwsNp5boeY7G61WQAz/ehREXssJmIRUOJOyPZlw4e+OwtAL6IkOR9dytqw/Cdu/sWNNTttCw7WigUKSLyCFcQCATEPcEEIqKbGqL20F9/f7KqZcmHJA0R0UZVZSISXBu6tW/liuY9uYJrOa6rAVEkMCsAmQLFgOL6AaHUppblT33d0fHsOEkxK2HUh499uzISrXtvdNzRnu+LUsog/9NDohynzFA4XL9+Q1sbgGEAYlZUxCdXtLRZdijiuE4gIkrreclleJ6PdHbMu2dF5V3E9asDWcdxGASA1gF1QDw2SHi+1qFIBPlC4caxw0dTyWRSKaUCJSI8ceKE8e47b14evZv5Jd7UoHwdeL7WWutAT86T65lxn+97vm+algFR0v97/75Tp06Otrd/LCRhAEBbW5sUCgVksqWeNWvXPb9ocfNyw7SUadkqHIko07KVadnKsqeHbYeUadvKDoVVJBpTruuOd3f/uvu1V1840tm5Q+3f/4r3r/KUSCTMc+fOmS1rNy79/MAXbyxdumyrgPUTpdJd27LjpqFMHRDTJgkRiFJgEOSzY2MXTx7/5vvDBz+91NHRJd3dJ0s1/0kkEiaACAAbwEIAiwE0VuZmAE9Mg+YHsBBACEC4c8eO0KwFmKQcOtRnplJHVS6Xk3g8LhcyGWJoFkm2VqbWVrS2twfo7/f37t0bzEXSUms9X/zpNonMVPFrl7Vb0Tn3NDfJSMRFS8zERjGQdh0MN4RxHQCm9jFVb9IuVscU4qbCmpyPnlIIN1tEHhKLqmVlDtAMsHncw57sBD4SA01TWA8ZqhSasi6SWQ8fKMHmHKBrRadWuOj0gcMFoKiRybrIX8tM8vr6YKbJehLPeB63pdOsr5a4G3lIzkOuoJEZHgecPhA1alrNkKZStJ1GLMhrbLVN3GqM4c+nFyALQNJFvKwFr4tCnS040hjCKQDsu414XmGJ0miPCX4OZ5HbsEHKcxJNKkW7GpZkpc/5LcPE1XH2XB3jxQsjTJCUZIVDUqVI+/EaYVJQFUhlffYszcaNWF/QaFHEooiJvrE4BraJ+LX489EWCwCcvs6G08Nsepyc+wdmASHdSIakRAAAAABJRU5ErkJggg==",
        33: "iVBORw0KGgoAAAANSUhEUgAAACEAAAAhCAYAAABX5MJvAAAFT0lEQVR42tVXTWxUVRT+zntv5nVm+qdtKaEtNdCAKUYlECUaLQuIDYlpJA4mJgoxhp+FCRtjjAuKKxckkoiJK8R0gXQEJWWBbipUTAkgEKmVQlPa0pZ2ZtrOdGbe773HxczgME5LfxDjSU4y77059373O9857zzg/2rMTMxM/9XmKjOrBe4pjwvA/Y0aGxu9bW1tpQCUXDCPhfrxaLTZtO1vbdv507Ltu7bjXDVN80h///Cz/xqQDAAlGAx64zPJozyLua5rTkxE9gNAZ2en9khBtLe3qwAoEp1uY2Y2TNtJGpabMm2RMm2RMmyRNCzHtBzJzDx4d3QfAPT19elZBrM6WpSQs9Te6O17k5k5kbLsRMqSScPmfJ9JmsK0XZEy7cShQ1/WPWzNfNNmS8OtW7e0YDCIZVXL9gJgIaRCChGY//F/Aimm5ciATw+8/c5bR957/92oqqrPACCFaMgR7vnfr91sJ6IxZlaJSDwYX6AKiEgCQEnJioqBob4ev99XbVkWE9EclBIkSy4p9pFGgAsADGiZCMNyxsORqY/qa6u/yQdChQCcOdO5/IWX1u8hUrepiroBwLxVz2CR3p6yVcUAWPd6Nb9PQ3//yL41DbVf5QKhfACXr/W82NCwur0soK80HCCZSqWXWYIRAUJI6fV6IKV0L176df22LVt6mRlElG5AWcTt7R01NbV1p71efeW9yIwTj89IKRiSl+ZCMkCkmKYtS0t93lX1a3dlGFJzhakSkdtzc2BPRUVJ9cREzFFV1cNpgEtmIidVZNlgTfc8B4BCofTKGgBkLsirF20yTDADipDyX2h+gJSAEDJ9rGBOiVZV/UwA4AoppASkZNAjf0cSpBRMKmgyOnkdAK+6ckUBINIvoM2bAYDHxsa7VA0khJRSMh6lu64rPF5dC4enkydP/XC8qalJ6+jo+Ls6mJnWrdvhWbEKyw9/fvinmpoVayORqEsEIqK0LgDQfOnJyIgorSlmIBAIqMyMC11de3e88dqx5uYPcPbsF9YDcRt27/YA8O//8MDGG7dHr0zEBY/HXB6bsng85mZ+2wv2ibjge9MO9w1FBr4+/v0uAMVbt24N5LaHB45WX99UNDh4TtP1ssq2E6GW2vqnXi3yeqoTyWRMMtsBv79aSmZm0MMLQUpV09i2rNGRkZHug62f/Nhz9eJwU1MQ586FUgDkrG27oaFZvz11yYtoVADQAXgzAZwRMs27ItNuAXAAKJuCQbc7FDKRV/SzLBhUd+5s9IyKfnVkeJjKy8oIADyxGDuOM08QlfB4YlxXV8equlqkUn84oVBIFK6beQw2aU0SL2YoAsCLiS04VzKzMt/BhJnpQF7sUkc8HzM/vcjYNcxc/PA2NscUFDHxik9BnIHtDnBCMtzKIupl5vvpyZ0/svcjJjcSQdEJLUy4YDjgKh8uEJFbaC9ljlxCI5THXXzqEFqERNCvI5mlNjs/EpHMTRUzK4pE0pUIWoTgjImPNQXl6UeF0zlXruRAAsm4Cz3FKBpLQly9B7O1NTsjEBORMFzeS0Qyy0xrK9AbgxE2IAwX/oSEdieBZG5fWEg66MY0mlIWLAdo8an4jhix9VXoB8BhA0FimJqKZiFxEYxEhR+nAND1MBrIg+IZA697VHT7CObJKnQdzKRtwfZLmEvOj/DL+d8iU1NcPjjDR+OCE3fifGySuSy/gjqHedPZIX4yE0gLZqKA6JRMpyMA/FsU2z3AmiIdG00TvQK4/HwlTmeftwJ0MCeWFstC9gSF6vzyJJcBQOdd/qyTuag7wqX5p11Ib1lSM+sa5CeW+g36FyjyE05N/3iRAAAAAElFTkSuQmCC",
        44: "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",
        55: "iVBORw0KGgoAAAANSUhEUgAAADcAAAA3CAYAAACo29JGAAAKZklEQVR42u1aa2wU1xX+7szsy7s2fuI4WOFlKCBCBOWVkNaVkjRJlTRVW2iiRkqTpkZK46SN0kqoP1aWqqZSo7QIgUKU/iCllbpQlChR86epQwop5hWMH4ABg42D7V2vd73e3Xnfrz92HQjBYGNjXIkjHe1jZs7c755zv3POzAVuy225LVMp4mYYJSnytkfsEwCFEPy/nSmSamNjozba8e3bt3sikYg6VePRJsNIJBJR29rahBDCAYDXtm0r+f4DD9zlD4VmgmQyHu/fs2dP18aNG1MAUFdX56mqqnIbGhrktPZWXV2dZ+R7f3/8Ed00I7btdNuO4zIvtu04tu2cMwzjnYvRaO3Vrp12Ul9f7wOAlpaWxYZhfsjLxHZcmpbjWrbj2pdwUkpS181dH+3fPxsAwuGwd9oCa2s79U3LsgdI0jAt1zAtxzAtaVi2NC2HpuXQsGxpWLarm5ZjmLZLkqZpdR892nIPAKxfv376ABwZTHNz+1rTspOuJLO6aeumzbFoRjdtkjQM8+J/jxxZHA6HlZsRosoNAFNLSkq4ZcuWsnk183Z6PdoM3bBcCEUjibGoEIqW0S3H5/NWLV6w6C9nz54NdHd3K7W1tVokElEbGxs1klpjY6MWiUTUfGq5+XkxHA77AeB89+e/JcnhrGlldIs3osMZwybJEx2dL+fM1/hGu3E4HNbyaWbMQMV4vRaNRsW6hx6q/PVLrxz1+70Vtu0QQig3MlOUlH6/R6TT+pnS4tCq17duLXr8wUfmBIsKZ6mKErAdx7AN88KxjvazP3j00d78ZWo4HBYNDQ3OpJMISXHg0NGnXJLJYd1NZQxORIezJpPDuuyLJZqSaT1m2PJy0qVuuUxnjYFURn8/Go1vGPFunmXFhJM4SfHWW29pZ5KqVwhhnunsWaUAOWaXUCY2ZQQAUV5evNo0JXTdoA5cltyF4vF6ykI+9bHCAv9jab31wLmunlfvXlSzv75+s2/LlpetESPjBhcOh7V8TWgDkJs3b67wBXyLJSnIyatNU8O6C0IRQggAXyrRLNOiZUISRFFhwdr5c2c3nurs+dnX5lXveOaZsH/HjgbzagDFdYB5GxoarNmza/37Dv5jQ9AXeBKKWA6yAkKouAVlsJTS1Tya4vNq4vTZrqeXLZ7/1/r6et+WLVvMsYIT4XDY09DQYB36rHV1Tc38rYUh/0qXgKE7cBwb5K0p8IUQkFJKr9cjpHT1fR83rXnnnW0nlixZ8hWSUUdL0tu2bbMOHm17cOHCmn8GAv45yaG0Yxo2XdfJtzICt6bzyEG0bcctnhH0+YPBmXXPPxuZM2eOt7m52b2m50Yq9vu+9e0lK1cs/1TVtEJDNx1FERqnWX+lKCpIaUZ27175Yt1PTtTWhpW9ey9570qmE6Zpqg0NDVgwv+a1UGGgMJvVHQihyTFWH1OmgHAcR4YKg/5VK1beB0AuW1aqXu4w5QoCUXfs2GFGIu+vDIZCjw4OZiQg1JxBTD8FKAQQCAUXAICmnVdGSwUi/9uZt2jhN0KhAjWRTDlCCO1WkccYIjO3Bl0WAEAmUyRGzXOpVEoAgEfzzgZy7gdxq7hjTOAkwbSejuWisHf0JJ5HLhzHcSUFpSSEGC3/Tw9O0XVLdJ7rbgGgHU8kOCq4iznkSiweOzvPnS8kKZRp6jaSMhAIiEQief53v3/tcGlpjf9AW5sxaj93srvbBSr97+55b39iMJHRNI+QUpLTjSlz6gYKfKLj9Jnt7Uf2D6xYsVygvV2OlucEAK229ong3r3v2fsOtbyx7J6lddH+uK0qqofTKDallHZ5RZmn80znJ/evXvNkdfVsuyPbn0FPjwXAHa1CEVZ5SBTNmBE42Xay+d416x4oL59ZmclkHECInN5SUBKAW1Ze5um58PnRV3750k9TieG0xxO0Bs+f+BKwq4JL9/aiNDhLO3Lw3+bQYPqjFWtWr6usnHmHbhhCuq6b6zGZC/r8A6183IKTJDIfd/lPmV8aoiAYUgIFBUrX+a4Pf/5C3Quf/GtvvKi6xO3qSBrAkIsvtUpfJXmRW4ezPQsX+kIdHR3qqlXryv/05tu/uqOqakMoWBiQ0oXj2JCSUFUVmuYBSdj2SFs1UXoVI8UxFEWBqmrQNBW6nkUmk2lrOd785x997+FdQIFbtbDa7u3IZoAeO+81Xq8ryPVT1dWeKrcg2Nt7wQvo7ouv/ubux7/z3YfLZlZ83ePxzFIUxes6biaVGu5UVCVQXDxjrnSlykvvCm604ncJOh5N81LCtCyjbziVPtnW2rL/xY3PNQFWsrp6gQfQ9R5AR8/VgV2r5VHyALW7FMUfCJQFTp36TObd7gNCwZLKYi3R32MD0AEonmBJ0OsNKoA1Aa95YaUztO2MLKmcqST6ow5gZQGYABAordbm3znLuXjxtD5YWGihq8sZDdj1mtV8R1yjomLIU11R4S0KVnhTyaQaj8eh61mUBkpF8R0zFBg6enuHZA7nhDxH+v0CAAzDYCBQwLKyMoSKiqQzNOwMDqbNwQLDRk+RC7SPrDHe6NMvcWkd1qioNpRK21Ycp1ghXZEbUII5MKUg5aSxqRAKAUBVh2RM0yR6vRIod4Ej8nqgxvtoT1yhmMKKk1fRm/7ycSrB3ZZJr8pvvn2KWw5osoDebPvXlQipkrzTcbmLZOlkv4UhKUhqtsu/mSbvJqlOhdf8aZMrACBD3pm2mCXpB4CkxZUTBUlSJC2u/KJ5tphIZrgKANImV4zcC5P5fi4/kyKeRRkFdg5Z3G3qqMna6I0buD9p81MSrwPwjpw7ih3tascuu8ZL4vUhk00DFtdmHPRZAnMTFv9OgZ3xLMquZX+ie0vQ2s/QoMFNUZPRmMl0v8ELAzqfy4fqhD0XIdWEyWejJs9HDab7DcYHDG5q7WdovNWPNp6kRlIIIdInU4z5VAQ9Al4LUG2Jvg1CuKN4RRnJiS7wvAq8C2Agv+nmK1s1Ngjhnhpiv8cDr4fwOwBMF7GllSJNclwN5djDEsDJAYROpHhACDxtuvjxQAa9rouXVeAPzXHuBiCuZDUhhBRCuAB8loM3sjbmCiHcK4GNTEJzjLtVFW84EnXxLLp0C78QwFPtKTadHEBoIl3HdXcINQ9wLQAc/pzlB6OMR0gVoPhsgKvzZ32xJmJkYdLkBwmDPwSAgSw7owYXxgw+kXL4QYwsvBRquWsODXD1+kiOHQ9G2fufft4DAO1DXDte1tTGWbW7AA6QFE19KDRd9M3qQxkgosvLcTB/FoXIDfhjQF9KvK0JvBozuN6W8KkCbwpCsxz8sVWFng/1L0qsVeXiIAAcJj3ZPvQJgQBJRQhxYMqSeJhU9sVYOMJe10qyn3aztCvD4YRLdmU42NTDsmvZH/H8vhgLI3lvTVkSH4uEw1RaSW9rkpvOpHnidJqbWwfZdyrNnR0ptranuKmV9IbD02jQV0sPo/3f2M/QsQS3HotzKQAcjvF84znOOR7jouMJbmu8Dr1P1f6TCcsxMvhJLzNNfbx3qu5500OiMVeVKB27YDgunks56Ajn1pWG23Lj8j+iaKvIyQnigwAAAABJRU5ErkJggg==",
        66: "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",
        88: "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",
    },
    "lua": {
        28: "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",
        33: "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",
        44: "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",
        55: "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",
        66: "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",
        88: "iVBORw0KGgoAAAANSUhEUgAAAFgAAABYCAYAAABxlTA0AAAb9UlEQVR42u2dXaxkV3bX/2vtfT6q6n503+vbbbs9Hnsiz8QxM3GwhEQC0iBFoATEJBpZSCAe8gAvIPEAQgoKygtIvEDEQ0TEC0LAAzKgCRqCEHnwQ1A+kJmQkTOascZ2xm7b3bdvu+9HVZ1z9t5r8bD3rnNu3ap7b3e7e8Soyzpd51aVq/b+1Tr/vfbea60iPIabqtKap848/saKx+7n9jqgq5qw8sOJ9FH3nX4IYOkioHtvPli79r96FuQK4Po4QdMPA+wy1GWgm5sP1q7j49PwloEvwX4soOlxgT0P6hBoXZ9+XVme38auOw2qafq/h8DPgf1IQdPjBLsK6hDoEObN4v7adsP1oIbQM/B1sB81aHoEcNeC3fweCK/1UDPQIczK9Od3boOeveDzPwLw1LUeThv68ww9A28aKN4Cjr8Y/74M6IeFTI8S7gLswFpfAfBOCcJLwM33QRloeTveW9u3aXh+3s37Hko+7xL0NkBvvADFO8BLHfTtFVadQT8KyPRIwQ4sdmitp6A+A9h9UIZp0nOHA0ve2QGODk+3dWsbevdu//d2styQ7r2H+j0oPl6CPbDqdRb9WYKmR2m1QylYBmttPIZAbTo3RyBciW9ujs9vY9hMEO4BYSvBDdAhcO/jsQx6KB2PyprpYeG+8QYIr18MdigBGWyGmoGaYxBzfN003Ru+ALBEAJN0LwINm9AMPMMegs4SciHoN4DXX4c+DGR6QLjnWm2ZNLZ4H/TtA/CzAOpj8L0CtLsLTEvwMtQpgwz3gOcz0GQjfth8BpostWcKYDSOHZ+e9Oci0CDQiUCXYU86yMEBcMVBm03IRwC+vAtxSaOzbFzGmi8LmR7Ycs+BO7TahcVeB02PwIZBq6BmsEyg+TwCbdJjRKvbqRo7XAt0CmA0gor2oFfBDgKdbEHCrdPSMbTmcyDftyXTZwF3bw+cvYObBWjzAGwPQPZGLwXzKXjX9DB5G9Tsg+fpb9OAMI4wmUE8gMprAGeY+VwEqgrFDAh1/Hsk0HoPIofxbxHoQYCOJpCFdNyE+l3o8S7khoNmb2N/H/KwkOlhZOE8qz05AdtrUWN3GTSdgqcMMtsgOwfzLIJsGGQMmAnUEmgEgBjUNsmiL9BgSdpb1VAV6BxApdGSQ4DUCaqMoX4ECYfRoicTyIFEjfa3oRsbkPOs+UHl4r4AXwZufQw2T0errQqwOQbNbZQG24CZQV0HpkkE7LoIN1tulgMmUNfF86pazNDy4Bm9gXYxA1xIgw4sWRRalBARqE6hZTr3NSQIdOQhYRPaumTNn0RtviTkhwP8QHBrsDGgaRmBFtMItLFg20Q5sAZss8W20XqJQB2BuIuAqyrCzNLQrZGIMuutQssS2rYJcAktNUIOAVJVEbYPEB8gowS59hG4m0Tgkw4SArRpPjvI9FnCPSnB1oDKIVgLbps0uBmw68DjcbRcIpB38Z4oAu2oB0sEIgdCuW6lB9Ai6W4GnSxX02ELiCZLns3ifQgRaFVDvO9BdxOID9CNDvJZQbaX0d3hgHYZuHMLbi14K2opZ6t1XQTtHTj4CJYZ5DlatBLIDqCSA4EBCmsMgaEIETI6gAto0F4erECCB6lCiUCGIcGBihJEAdI2QFUDdxlUechoCmACOSnBGwBwG4JrwE0ANwYrdHtvggbrGJQhqyotQ+aLvIg3AHp74Iq9MpjuroNbWPCVBuw7mLKAKS2MdzDewhQWJngYZrA1MPkwoT/EDO5rGOE1h1l67eA9hu/NDA4+frZPbSltbJvvYK40sc1zCy6nsS8nJbiuweXt2NebRex7Xld5+83+yr60F3FZabiTPngdXNuAOws2BmwZ3HXx3DDYObBncF0neXCgwL1MEEAc/2byjjqFcii8I1DNYDe8/BTq4uxQ4QC1UEUvD0YgWkSZaJpo0UUBCRJloiwhPp97iK8hzkNGHrJKLp5qIPcrFfYi8Mtw/7AGfyF7C5Pohq2CW1gY14Fh4uPOgcFgMWDrwWEGMgwmA+oIXBHIiLOqhZ40aOctug4FtkoUV7bcTqlem240ZwZrAhooXoIhQAuGOomDnFWoWqghkAZocCCrULGg4EFBQEUB8h4UQpSMDkDZAKiBOYAsF8bEvgKQP7wGfhXRNwYAvHlqyZNWrimfZ73DiUQ5nERYUFWBp2W8pNbBzVbrPYzneM5JewODqQSZpjNclWbewB9MMZvUqD6/++mL25P5KxXNXrXj4ku+cR98/+bn/1kTCkcE1tQRaxYrZzC2t1ygh5z0WIzEwU5stGArEGsRsjUXJcR5hFWWPOkgbRv95DwZ6TrocCKyzopXWfApbcmak3XXHoCq58GHBlSlWdg6uMHDaAKrDOZ0BAYzQLZzxTHKML2Dw2f35k+//NzBL9bF7OdYw1d4VJSgMfz86NZ7t5/7BzNXtGXhKtFCKLWvE8DEAQxMUBcAKNRYqBcIQgQNA4gBGYHkUcekL0YEZCzgOqAogaEls0ANR59+uwLjFqS6BroJYK+Dbm6C8pT6DYBeX7H6Ztdt+Sx7DS+8ABy8Fae/eRJRTMGNBbsGLElzh3A5wZ0HmFrBoQXrBsgEGA4wt4+Ko+tb872vvHzrl+qi/bqpi2egBJl5SAsPHM5uHlz7u/dONg42Rm5TpAhM/cBcAlDqlyWZAEWc/loDUiTQAjIGEipAT0DGguYCGpm0IhevALgOMAW0A+AaQEpoHaUCh4Bs3IgD+zOvQd07kc8KrwJDj8KuG9iWrff4LfDzaZnRmrRgExdyOPjo41qOmpst1jA4BJg6W20FNgIrHcKtFtM//eL7v7i1Mf87pq6eQxPgj5uQ3F81tbH3Dspf+/693Xd2J37XtYWHPev12Owi5XtaTDBUEUGLQkIArAdJBQkK1PFLgUmQDSfZSfdBoNaCWaDmGGQnqe8W9O23wJu7kIusWFVp5SC3PLBVBrSZ1nIPDeg6g24n3XXZz03eQmGj5hoGBwPDmuAS2CqK4ymasnCTn/mx7/9qvWW+hlbgDo8CEZiIjCqC2axNc6/7nbc++OJ/fWrD70pnAxEIYcV6MEBqoCCQBZQQLTeDbltoVQFKIC8QG6I+BI4yEUwvF9bGJcuyBMRA22TFDsA1ht4yoA0LetZDO9Pv0qwY8Fb6wWf8ujywLdYYrsdVsem0X1swafqbXbHshvk0oA3h3ptjdm3r7nNf+dx3/029Zb7mDk+Ca1olUgMoiYoSK/t5O//k8Pqvb1WoAYsIf+URZ4ACpgAKAewBCgQuChAHMJfgEOLBDPaUxgJKbfN9e52Lfei6aDTDPk6n4Pk0MqiPo5t6s1iC3C+G0bkTjc3v9bsSeWDDHjA9ikuOU47SwIPpr0lgTfYW+Czc53c++YkXrt38d0XFP959ehQANQSQRu8VKipmXFMzM9/8/tHe9+rKT/IsbM3BqTO0AB7i0XowFaAi+9WIXwBHr4Y5DCAP2u059iWPJZz6OmXQrolr2tgD7EG/BVbXoM3vrZ508Mop8WtLsQnX42akOUpeQxOXG1sDtmlNgUcgdr3lZnfMCOxxi+aZK3eff3b31m8Yxm53MgvEMIAieVVQFTCpcSdzf2f+zDeuGIzhItwsBcOjd4d64MugPUBUDCYvQ8gUIXvq2+sZzA7Mo/h+tgO3Jva1SCuB5ijtI15fYvTamQglOmXBQ3kYam9e3zV78Y2nDOKtfuGcKFnxAG72cw3DdAoZ1xh/7uqf/JoteKedNYEIRlUwPERU7KhE19H/vnnv6ntc+pEzVgNAXbzEFyBDSI8tAV8GXQRQ24IDRbgrIFNF/UwyQ85SsVj8T32exiuWzF5kkqfRZdlf8cssedXgBgB4qY9NMAY0/SB+g9vboIX1MtgZcF4Rq+sEIHWEA8xJwPzHdr71K+Vm9aXmeBaI1KjGKdfwUFWAgKnf+G0RCMEugFobB6BBvASsPW29y6ABIBC4SNa8DJnSlxBCgs6n++Bd7Jvl3oq3t9NW1wdxWXYRt/FS73Utx9nxqiXLsgTdfL+33kMTNyinHLd5FtabLJjqOO31LloGEciqK263OHp55zu/sLFt/0p779hHyx2sJS4OgTHg5njWHM133q7HqHVVyGkAYc3K2hD0CmumEHq5EE6DXtJwDnGmyqkPhsGUQNNgz7DZj1qMKynMIFnxzffPDna5WbxKHhYhTM8Ae3tA9nsNg+Ycrdd18WACURchs4+XXRw8Cn9tMn9qszr6e75pVCSYOI0/e6iqFKVFCPze3fnOxxYoodAF0GWw6x5PYFdYM9XRFVssKBGBfEhQCRRy232Cmxb8cz9bEzcM8qatNaC9PQDP9OFeq2SCV8pDvhT3QXfv9oMbM2gyiftkeQ9t4Za52EBKizY3Z5g+N/nu3xht1ddd44QoegtrDoUheCnem3l0LN6ss9TVwRGnQROBAp0eDANFV84n2AvQ2QtJ8H2Sh6zFbdoAONX3NNjdvQuy+2dDb4cysdJNy77vsjwwg7pPB3tow3u3OOd5KPwLo+OnSzN73U3nqhA+By6ym+a8+dA+TLDcALIdTERouEMSQKFYbcWcPRC31Le82/JplMeVMlGc76ZlT+NMPO5QHgAAY6Btk0V3fQNoYL2HDtNrk3f/0nizeqrrnBCUoIJ1h6qQhgAf7O11MRCLgam3ugshD98rSwWGUpGsOPj43KnHs+V2sa9tG8MKcrRRlonlseu1ZcBD/X17OLkYxI0xgzbSTi8RaFT3g0hHpxurWugGo67M9OfFe4UqXWy9QuI9PEYHTODkHOM8oOfCXpaLZb85PZ+tGEt9WNW33GemxIL7YEVr+0nH20s6zOv0N9/MUXx8xjHihhlEbX/JZXnwBGLu+ARor2989KJh/0ozawEoKy7+D1AQiRkCvI/4r3Mhr7RinB0ci3Tvl2QCAChdtfM5aMaDIMVVM+GBDvMq/c3nQ/3N8WF5cMs7v2X6JzaOeN6hG9vbXx6Py0JEJK5zXXzE2CYNIUSLeoAw0bX/zyorPjULTDLh0muK1KdyEFmU+zxJsXJDHT4vKn/lIHfn9sCJTrfJRh8rloNAmEBuYMHkE3Qz+ykQsDxbW3+oEhMY7RWjeJhgZ7rIihevXXouT1y87y3Y5cGt61/bcB+UOAwUv3P7EoNcvg3D9k8NcPl/YhBStA25AXSFjgkVw30hOIdLW6+qGgNY014XA6FHmF42HPh8P6NbPFYMX5v7Vp0N4coD3SpmawEvexA7O/35fNaPrOkzY8RN2fuUqoWMDEYEv+tDgIrSZSwYqoAIDM1vfAZJJ/QgUaU+WbQfDHQoYx+rgVQQRblcxWgVw3PjIoZh+5Oz6VNnBgkfEMbFwTZUd4ILUAhdZoBTCHkfYKh9obQoFQ8uE2u9t0tMXNa5iMt9naxhdGmJeLhLMBBUaNWCzjkHN60DafeFreLwmoftKPjPXCbCI85sfSyAPYCL/N4zfjAU3nmZjIvJhvnw5c6hRfH4Yfx/ATgyE0VaJbvsAYr7liXf+gurRvnP4mYegfQ8FOCt7b5B07NLmroM1hqYzl09VOAuW8q4L+lJiJnOWhTc/Nndcv9zwrYh+uwgG3MxXF3jIi73dbqG0YWAl/N+h3loo3EftQgAbY7P7XqMRI7nppgHpQPDyGKBy87kQpCwMS6qLfvdnz/pMCfy932FXXKAPBtmmr4Aq318G7rYx3aQpqAKzQk3y4xWMeR16anDPLScKnUqbD99qhb9cyWBZi1aFfuuYYLK+gWeNQfPZq2OisOv7VV3P+dg28/Sipet1GIAM92GwYWLvrV9qsIwfWyRo7fE7ELAT13r88kWl8VJzOYZXjai0EKhWqRYMIVWADoZf0tEom3e32BHzgcZ1WZr2771t7xgdj9WfMZ6z5EFXXrO+yRzNvWliH3L0fOLDQmBTk/OpvIO86XPBTzMWt8OMcdsIvGymKbLpBpIRZf+cTHiTuoS5Vyf+fbJdO4IymkqfD+QzfFJIxt187PX7f/9aqv2kNmbh5EGVehwgNNBPkeWN2OhRXqNS33qBtKQ+5zz8yYS2WyvSD4/A3j/q31e2BnfMaWnjgU6GqUEk2qQcDKwYJFSCK66M3/xvRDM23VVQEWlDzy83CEiFESwXf3JP6xl/4ZT2xCvH5BXwl1hvTnychhyNXzOYRD+WvSpCACgVUoLG0HH6UrObLCiMEiO8uFhFZBXmj6X1/sY35U192Qg8vOm//bLoQHGgY6cRdPJ5m9ZQxRXGuS+XDYipbZ1WhV09en6938VHpAAT9LLxdAHOQ/uKuvN8qCDUXjYh1V9y30WTSzkdC50LqPwSnO6RMIpq3hrxSjoQ58hCQCYAVX6NqU8nXCiCmUe+1oxOdCf/B+Hx/M7hSUWEb2PWR2gCibwybQNGyN55fnxb/2TwPDe2o6k4XM9BXNWCs5Yrz0N1NgUU2xP90VSxpIItKpiguNwgPPhdDu6DvrWZQa5Gy4m5HmfstaTDotAy6sQGTRgKBM52HlknD0MVz9pdfONcV2Qqoje58RDVUBQc3wyD1tj/9OfL7/5TzmAA9Uzo629CK4fTC5Oaa6BGtdbqjVQEYhNbdcleRjel1djNtJQf3Py4ir9PQV4lQ77PejODjRs9Wmo02nKA07CXxQpWryIjVSFBi78lsXkXvjz/+HeUXOrKgyLBL3fKXSUC5h7R/Mwqf1PPz/6zV8f8wefO/LVp0yeOXsYBnpGFpakwShEDdQC2ixNgYA+Gt6m1K+cz5EHt1N9l8hkZyfVpFijvwvAQx1uBjqMj4H9/dMyMRJolULuizJZcwnVJobn20XIvrOHOrrT6N6/rEpLBIT7HeyQxJEoWnJh/Bevlb//G8+Pf/cvz8ieNGxnXHgeunJZcw16q0WCupCAFdZrctstRJvYp5wpWpSQKiUwDuVhfx/Ax30Zm6Y5W6KGV81qui6WYVklE/VevExksRkR4YZkxZJyITwVbkxu6yN89RsHx/jm1mZlQwjh/q04u28ws3krIn5jp/roV75gvvHPd+idl46dPZyLncaVPM8FeSLElbgMVxVqDFSTNLBAjIGIQgComJg9JKkPQRLkpGq5v/UeZKU8vNDXnFh2XChFuJ9K2cpJL8N0rfJpcPMRzNyCqxLGNmBXwBQp/y14mGBgbIipA2JgDMM4B1iD4ml649+OKnxpOmsDExl9wPo3yf/WjXHJTedDoI3/OdMX/tuB+/K3lTCFoqgNChEYIk8eHkajNAib4EPhFVBjICIIGTQHBBGINwgmIBiLYD2CKxAKh+BrSNshjDykfhah++Rsetf+PmQ5tWsBOG8zD6Pb9yfgyoDGd8FVBW4amKIAdx2MtRFw6WE6jskv3vcJgTk+2IorOhTtSN5/7lr5e//eGOzMGxeYyDzMlFdUhYl4Y1yi8wHO2e+I2fzdeXj6/0zl8++34eq9xqIhRjAKmQWEsYEpxU3YFCFJgzQGUkuEGwwCBwRrEZxHKAXS2QTYQ8oSwTlIXSO0LWS2A2kDdG8a8/Cy/g4z8mmQo7Gw4i/8a3D9M33S4fg7YHsD1IxgctrW0IqDg7Eexo/BNlkyM1gCTAzAdsUsFLNtfPsndsu3/1VhsXsyawMTm4dcWYDGy5xGdUFlYTBvPZzXe6L2Y7C9pVJ8FJSPRxVPGmdv3sFf/E/JVRORZL0mAjYBwVsEO4N4i2BWWG83gdRzBH8TOnsZskhO/F/Qd/92TOsapnStdHeOvwhFE/eX2gAtd6F2HzT5U5BPjkB7DG08hAWUcszIE8gKECTGhQGAEVBgwFPhxsaN982X/zh0m39zV37vX1zZqn/88KgJqsrMRA+xiclQYN50Mo+DDFvLV2obrhDJy0Qdtq+Mcev20UcNv/L3g0eoGRwSXCOQQFF3kfLnQhE9COchRqDeR+3dD9CntyDhB4Df7ScXTQPNlavOW4vQ5UKaXZcyza/FOgrhVqwUMknp/7nugk9pqSHEhtnUULGxA6IQT4W7Etx4zi98+GH4q79078T+5uakNGVhSESCiOiDDoBJljk5D+RckNm8c20bR66bn/j/clP++tduuZ/8I8POBEbIcMX27S2KQYptON3HyQQymkQGuabEsKDSkveg5040sk/cNPEN2gD9KK0abQfoQSpmUXtIVcfGeEmQBxmUJg0cQ8glXGXtuH03fP0fHcyu/7Iof7i1UZnCcgYt+iCwRVTiLRSWeGujLED2w3vtM7/8bvj6PzYG4YpxY+bCL+CmNg7bnPOXfYh9q1PG54HEvnsfWbRhdYmDldvXl0mjLV4CHbwVM9BPSvCpRMQOpkiJiMHBrExE5FTCICUihuDMrCyONmaf7j1lf+evWdz7+qiiZ7wXNK1HEBUiaEzQopiYdVobokcb07XIMHFdWVjLmLf6sceV/3zH/7n/eDK+uj/u3JYxRQgGQU+iz9sIZGQiVBGIsQghQEwR752HFCVC7SFuAmkdJCeG774Gce9cLp2WVuQqr8yyX3gU3wEvUmkT5C4NeKtSaXmQvcOD1C5CjIJvpQgz4GRbP316h//gZ1nv/BxC85XRuCiZCD4IQjpUF7obfUDDsIYhqpjPXAdT/5HQU//9rvyZ3z6kq5+MgY2KnfFUOEXMvpc0uFmJV9sQ7nK+ctkhZLjbAdr+ADJ7ebXnsCwPOVf5h54MLk1nKiYzD4XvGDNDqK7iuy+O9AevkNz9KUb3IiQ8JeqfGrRXmewdsLkjKN9T3vnWnJ5/+1N86b2gaEvBeGScbUUD12XQLpU2+CEkg9OaehEr/eIz5QyejvV5LgPZuYEl99VOmAg0T+UMRGZWtVBF0TZpvXtEqKoCNbc/uBIoRO9EjUr1/L3WoZmnzasaKAmuInLEPPatQkdp8UYGcLPlDutGXAQ3F0t69xr01RU1I5YrUV2mXoRmyPtfheLN/olXAblzLdZPqAPYBygmsRzLPPc00TEF1HL8to2FGoaKg3oDTQU5lBzIMDQQiGgsMVy/K0pPlSdHqoU2beG9ef7WYouhBGwLQ+TKMbnKaqFqVURKryg0SFzsCbkgR50KckSNFUiEWJYQcDpfU5AjhN5reHVNQY7z6sTzOUXWFt/Mm2mVqGli0bY2JNeticLvQywoNPKxgb6ODQ5D7yJApumyNAHBz9KU1CBwmkFxQGBB8KH0oKIDjbuSC2cMpCZwXaWDwMZASi4caNyBis6H0rMM3sfE9x5+lrUI0wesdtKG2PcM9801btlyzR66bDG6VXr8IEWRcuLisNpULoq0iNcdFkW6RGnFXBQpr0kPiyINq0+F0FegyiW+qhpyJNDqArjn6O65RersqrLaA8inpGLvTVBekruBWI0J1wDchmwAOCnBWS4mAm0suKqBNm23mALqOnBVx07nhL9UVKMv62ViZj2ZS5b1CqnoRujLelGGnMp62QLSuQjX+dNlvXbuo6zXinrw55b1elKY7odRmO5JacXHUFrxSXHQx1Ac9El520dc3vZJgebHUKD5SYnxx1Bi/EmR/MdQJP/Jzzw8hp95ePJDJY/hh0qe/NTOkx+L+tH5sagnP3f25Af7fjR+sO/JT04++dHUH60fTX3ys7/97f8B/SZrGdP94l4AAAAASUVORK5CYII=",
    },
    "lua_parcial": {
        28: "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",
        33: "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",
        44: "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",
        55: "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",
        66: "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",
        88: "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",
    },
}


GLIFOS_PNG = {
    44: {
        "0": "iVBORw0KGgoAAAANSUhEUgAAABMAAAAZCAYAAADTyxWqAAAEEklEQVR42u2US2hcZRTH/999zp07dybJpHl0JglNb2ma1oqOSN0YpIzMQkWQYC2RSKPopqIuRZSSbARB09ZKu1BxUYsi4kaNNtVY8QGKEkvbSGJsmWQyrzv3NXdm7mM+FzEybWnqxp0HvsX3cfjxP+c75w/8H/9FEEopAUBulcjdDDA6Osr09PRwx2ZnKSGEAiCHD0+T+XktmJs7EgCg/0YJo6oZEYAEQADQlU6Pbuvs7+8FEAIQGhkZDwFgbglK7tsnAVAymcz2SwsLRwqF0lldN34qlcpzS0vLR1+ZmroTQGTv3rS8GZComYw4ODgYGxs7tCefL5ytVh27VquZlmUVnVrNcBzHruj6b6+9cXw/gFgq9UC4Fci29q9PTsiXL/8aOn3m/Ze6uzoznudpMzOzn74+Pf1xsaQt71C390qhUELdPqh+8Mln5+q23VDVpJ/L5ZrXqBoZGQkB6Jh4+tl0qVxedhxHm/ny3EcAHmb49gMAHnrzxKljtm0XTNMsnXz73ScBdKTTY/LGT29IJLFYjAfApfffd4coCG1uw62fPvPhj4IQbgwMDJSV9oR/9MSpXwzDrLAsG9qza9ddACTXtfgNzj8wTQs4AKF4vL2PYQjv1Bxr/sLFVbfJlQzbXhFDofzipYU1XTfKDCGMokS2Aojk7CwHjJDWOSM11mYBCDzHygxh4HmeWzVtCwxvyjxrNXnGCwJLdn2vBkIox7ASAMnTGuz1ZSIIAgKAeK7nNykFy/JcNBqlcG3P5UXf9wMf4AKR5zlQStbvQFOSCIZr18JYlqUAaD5fKFNKfUkSleHhobZoVGR6lDDfrDlsn7pblpVIBwWahmFUAHhdchi4KNFWGPV1+ADw9fnvFl3XrYqiKI8+8uDdpmmSgq4pxWK2efiZQ3tjitIdBIE7f+HS7wB8zwsC4GfaOmcEqDPhjt7It9981Tj42IHbtsTjiS1dWxLb1KHa1T+XrfEnJlLjjx98KiKH4xVdX33u+RfeqztemeNks1LJua27SgBV7B9K9YbD4dtHHx2byOXWFmuOY1mWVSoUCpcrur7mOI6paZXC5OSrLwJIDQ6n+pPJpLRRYcsGaIQJJBKLdfI/fD9bXb66urhz545YOCzJgiBEfd9vrKzklo6/dfKdqcmXz/cM7DaNQrlSLHbXgfUNaPUoAlUVImtVRYkrnbkrf7QBfvSee+9PJpOJiKZV6rOff7ECOFr34JBl241iu+CZ2Wy2AeAG2LprJJOiYTTDUrsc4wiiq1fyAmASQKKdWxOeGOJtvaoZUYaxc7lcA0DQ0qsbbQjDw1w8H4gNgYptLBUDgWeZhtv0/abreUxd0zwXuOL9rYhuBtt4Z9bPAItkQJBlKSA3gYvB9ZBbwW6Ws6lV/wWhIdXmh1UQ4AAAAABJRU5ErkJggg==",
        "1": "iVBORw0KGgoAAAANSUhEUgAAAA8AAAAZCAYAAADuWXTMAAACT0lEQVR42u2UO2gUQRjH/zszO/u4XI7N+UK4aHF4WIvYCJcm2Gh5YC9GtNG0gSABiZ2NSCAWNnZiZcQipXXABwSRiFwkrvfYPLzd7O1jZixyl5yX3GF6/zAMM8Pv/zHffN8A/3UsaYP2y+WHdGICZHUVcJyzanHxjgCgOmOAWaVCr09N2QAMAByAdTBf0gcF1PYOT2cA2HPz81eqPzaeNRre63q9/uLe9HQRgFkul1kXYD0gK5UMs1C47Dx6PHezdKF4mzP9jIJKpZBB0k6fA2huWFYIQABQ+/Dk5EW+vPwSS2/XHpwbH78fBLu1re2t9ZFMJp8kaVivNbMAzFyjEXcjky68Q5sUALds+3yz6X2dmZl98vHD50+cc1sIQeM4sgDoYThC+mF8X1mXVr5gvFl69+rajcrswsLTL4QxvZtdAVAARIhE64dVww5Syq347tSt9zXX3eCcA0qpw0n1cAhGtZpm0dotFq9GOefEdhzHHmVMdMNomnbofQ9gQLiuGwXBt4BD+AB2GSVCKaUdBf51546BdF0nNU0rBSAIIXJYeZK+tQIAQsjQMhwEAwCCHrM97RspID8MthQhVAFIuc41SilnjDJOmQAgKdXVEHhFGakQgJGEUdv73Qp++n7wS0oVAEgty5fDWpLm8yVbiJ0xmrVPMqJniVRJK4g8GHHDdzMtYC3ure1eSc8R8Widtdp+WyrR2oZGxGhihqBO28dqt69Bj0zj5iaiwimRi8xkLKe1ZcYIOY3CWm0sBlzxLz8M2TMvs07rkiE/z/H1ByjxAHnG2CDPAAAAAElFTkSuQmCC",
        "2": "iVBORw0KGgoAAAANSUhEUgAAABIAAAAZCAYAAAA8CX6UAAAD1UlEQVR42u2UXWgcVRTH/3d2ZyaZnc2k2U3WTdZE0sTAtqXiQqjxYSjSstjaVkQJmL4oTVDfBMEPZF8ESQiC1ocW3ypSFASjL2pjQ0yptE3SJKWLqZHtupHNNmZ2Z+fL2dmZ60M2sR8bEH31PN57z4//Oed/D/B//OeglBJKKfm3+UwqleKSySQPgAXAJpNJPpVKcQCYfwIgAPyJxFGhBmh64uDTXbJ8/BEAzQDYaCIhALK/9nanSLB9AwNBAM0XLk6/mM+vfakoylVFKV7L5wsTly79dApAqK9vIJhIJNidYL6BTciu2dn5tw3DVCzL0nRd39A0fcM0Lc00TTWd/nkMQLi/v78JgO+Bkmr9aHrjrXcPlkqljK4bhYXFpamRkdfeGR5+9c3Z+euTmqbfUdXy2uj46WMAJFmWG7ZU+bdI4fAeP/AtPXHsqCwIwsOGYRRGXnn9iyuXJwsAmMUby+VvJs53C4IQfmz/3scBXJak3R4wbd8DKhSWIIoin8ut5qWg+PXt31YL6Vu3cg91xauOZfJquVxxXdcBwNi2zQHgTFNzaoroNuhCJlMNBNqYwRee+x7ADAA+HO1kGnmOWcumvY9Pjx8WRTHsOI7+w8WpFQBsuZylW/nbIKx0uELruhnuijO8JKLqEMfzTCazvOB8+tnng8nDT53w+33ctdnrkx9+MHqzq6+P5HK5al0TAnEuEokEoo8mwrFYbweArqnpmfdUtVwwTbN8dXbuu13hjiOtrR37I93dbejp4etZgADwy7IsAsEQz/O7l27cPKsbRskyzdL0jzMTUkvbs63R7ic7e/d1h0KhYL3xAwATO3CgEUDToUNH9q78mvlK1/VysVhaPXfu/CcAngEgA+gFEIpGo8Ld32VbVjz+POe6S/zgyZN7Tr308pgkivtcz7Xm5hevnDl7ZiYSiTUEm5s2OmPtxZJmLH80/v4v7e3tztzcnHNPWUNDQwEA4vz8wphlWVVVVX9XVfVOsVjKG4ah6Lq+YRjmmm1XrEwmOwqAHx4eFu43JLFtmwDg1zeKWrSk3rZt22IYwgCEUEopABDGVxEaG0p/KIoGgC8Wi96Wj8h2f2IxXvmTaRZYNuojpJ16aKYgPsAFQDxKmCrj8yxC/SqIs65X6Hq40VOz2WwFgEf+7lWclSRDsIkt+eBJLvEH/NTjNm+JWwXxiOtVfB7MKstovMdqqhowgbRzt6JNH/X0sC0KeI4D77A2Sz2eoZQSQkitNNtjHd6pVGArLbCxsuIA8FDHTEzNmAxQIYBz3z1LAY4Caa8G8B4Y/w7bsu4ar3f4F5Szr9I96uLJAAAAAElFTkSuQmCC",
        "3": "iVBORw0KGgoAAAANSUhEUgAAABMAAAAZCAYAAADTyxWqAAAEPElEQVR42u2UXWhbdRjGn/OR5JwkS9PEZE0butlFbLMZXAOzghjYVtxYq1JXUSYOvNiFrBfCLvy4KMKYxU7HFJkTlZbJ0NVNBUGYbe0HpW5S2q6Yrh9Lmqb5WuM5SZNzTk9yco4XWzv2jYJ3vvCH/8XDj+d9H94X+L/+iyI0TSMAEP8a0N7eTre1nTQA0APQAdC3tbUZDh06rfsnYDIQOMgAYAAwxkeqXY2NrY96PE+4ARgB6P3+JiMA6mFQyudrNAEwd3aeeCoUCn+aTv81kMlkJ9JpbmRxMdp17vz5fQAs3kDADIC+H5D0NzUZAVi++Lr7OT6TuSpJUk4UJZ7juGgun+ckScrlBSE5MDTyJgBrINBqvunwhpNbrABlUsMGg8FqPfFRR6fZZPJmsyvxU6e/PHuso/PnuZnZqbq6OqfJbLLZbeXbwuHkwOjoL5mamubS8nJQBQBybeDeVic5Pz+vNrc0VxEEWS7LBW5oeHT43bePDM/OhsXjxzsmvr/wUx8BTSNJssy/Y/tjPM9TbI1Er9lZ/wR7erTy8hqqt38wPRcMHSmqiiUSiagAxHh0pkjqGIvP591E07RJECS+72Ivx7J2Jp5IrN4J0wCoer2ghBbzK6Hp6Qh0tInWDMzF3oH9VmvZZrPZWFXlqtgSiyfnurq/+e7X3/q4qs0eMpZKaXc5A6ClUvaix1OQylzbSYg5TE1dUfz1vl3lVmu9LMuCLMsrC+FI+MIPP0ZAECopF1RQlHaPAADAQXHcjJJYvCYlElGlVDKwzo3O5ct/jE+mkvFYZWWly+PZ4tvf8tK28EJ4aGo+mPJXV8tLS0vKbZhAIEDD69WfOXPOOzY+/trg4PDBphdffRrAkwB2A3jhnffeP8rz/JIgCLmhoZEPATj37DlgWQtyPU2n06lDMIhNNVX+rV7vZw0NOz555eWWBgDFx7fWUwC0S5fGljVNU1VVLbEs6wBgyOcz65uwBkM0GoXZbLac/PjUNVEQY4pSWn32mYbWw4ff8muqSu7d+7z9g2Pt+yiK0hEEQf45fXUBAKUoxbs2gAA2MbW1fheA2rPf9hzN5fK8KIpZns/EYrH4ZDrNRURRzIiimJuYvNJfWVmzy+Jwe2wez3qb1C1YFVkocJStosLU/dXnSzabI+3c6CxnGYORYRibpqkqx/HJoeGR/gOvv9GVza8krcYN2ZSyKmBlRcEdS0q5XC5DtqgrMxsYx/XYrAnUBvvO3Tsr7HabURTF4uXfx9LLyfnrrKVC0LNlabJQ5Hk+JAJQAGjE7a2Ccji8DEFIJqPRbM3LoimdiNOARAK0xtpdpUqrTeJXhawmqjmeZyQgqABQcY/zQQCg3G63ThD0er0eBpom9SWdjiJIQlNyQkGWSwWWLcqplLsAjJXWQHjAcSOBAAksk4BAwl26oVtiVGB+DaDdfHgY7EEa7X7CvwEL/uFicPZmSwAAAABJRU5ErkJggg==",
        "4": "iVBORw0KGgoAAAANSUhEUgAAABMAAAAZCAYAAADTyxWqAAADeklEQVR42u1US2icVRg9997/Of/kVZnm0bSxMYiMbVos6kDBUGls2p2LItRFwZWIqFSahVSGgoIrIVKpUF0otFAiKi2GKK2kKNJmfNBFbScNFkLSmcnEyTwy/+P+/73XRZIyxqZEN2488G0u9x7O+e73HeB//KcgG7mTTqcZAFoqlUg+v0mNjp6MAKiV2jBodyplA7BWKgbAAGAD0DcoZplocHDQAeCMjX3z/Pz8wlf5QuH8/PzCZ+n0u48BMAcGBrTGB9p6RKlUysxms8aRI0d7n0o9edI2zO0KKpJS+S73PwFw17btAIBYtavdt4979jAhnNjMzEzsxNtvDVuG8bAX+AuMUl0IwfP5YhMAu1gsRn9RcD9V+9t6Y5nMZVy4MPZCz7buQ9Va7e7k5M/XNE0zpVSMB74NQA/DTeRBZLS/f9C6dGlce+3Y8BN79z79MqUUZ8+d/3ry2k93NMZMQCkRKQaARhFfl4wkk0nNNMtWc8Jqe/3VV445jrPlZnYqc/zNN77f3J5wpFLyQWPV2DOq64lYJnOFTkz88FJnx+ZnFsvl2ePDJ740GGMAQAhZnStmmibj3KMrpKpRGUmlDhvXr18hI6dO79u9e8fRKAqXznz86eeXv71Y4EJQHnIBAEopUq1VWRAEmqspHRiga6XSoaEX4+PjZ+2b2amRrVu6Drqu+0dxoZRjlDIJKWKW3dza2pIQQoTVWq1UrdQmdu3a+U4qdXjp6tVRH4BatUk8b4kC0BlhJiFEt20z3rt9285lC4QIIcIwDH1KKens6EhqujEPQKN0Tlu1eq9nc3M3ZGtrB/vwozPn4o6TqdfrupQSlFLK/ap3YOjQjmf3DRz0fb/6wanTI9NT07+0tPeY5du3a2s/QE37fugYtj/y/nu/AvgdQHx5/wwL4Krv0WT7gef2W5xzb/SLi7cyP373W9cjj4tFl8u/kWF2NowlEvX23n4lTRaGgV/VGNVsKx6bvXPDooQtLVYqec91y91dXUu3mpo86MLN5doiIKfWzgoBQNHXp3XW6yyKIhpFTYwbMJnkzRrVHjINq1lKKYIwXOBSFFv0sJLL5XwAcr08Iw3nBD09ektZ2ZwJR0bcAiGS6ZbnEK9WLBb9xkVn66SGuleVigy2JmQbd8O25pgvHcuNy8AtFLo5kBONAbnRcKNrFMt/k7T/CH8CjdSIToT9uTYAAAAASUVORK5CYII=",
        "5": "iVBORw0KGgoAAAANSUhEUgAAABIAAAAZCAYAAAA8CX6UAAAD4ElEQVR42u2US0xcVRjH/+fcx8ydgcs8ZXhUyqOWqoiEwIqEldFATK11XKi1JO5NY2Js2dQYTVy7YEFqTLUVWxI1xup0QZSURaGdBGmKLdAGaGFmbpkZZubOnPuae13AEIRWd678kpOc5+98+f7n/IH/4z8Lsm989iyJAnwkkyH5fP5v67IsO7qu26Ojo2UA9pNABAAPgAPgABC3+5VwAFhbrYkAK+Y2zMH2QQBAd3c3H4/H6cjIuSPRN1/7yDItzjQtOJXbCLFFQaCAnTh69K3PpqdXNqPRqDU+Pl7eDSItLS18PB7nqUCbPR7PgF0uWzwvuAkB3eLQMqXEZRjmMnHzXwBQFUUpVxLZyUhRwAHwMKYHTcPUHKesTUz8/rOiKDleFHmHEMsreTSe0sTa2poTCAS4yclJ7AURQchyAESB53wcJYJu2Oz08CfX7szfeLC9rwSAAcj7/fUGz0dsIOPsA2maiwLgJEnyEkp5XTdYV1eHb3j4g97GhoZAPldIjn//w28Xvz6X9YbCdllVdgq9O7i+wUE/gOaL317+vFAo5JLJ5IKiPLpvWaZhGIbGmFbIZLNLY2OX3wMQ7u3tlXerSisdyzQJADsUDHl5npdkWQ6XSqXihQvffTU2dul8KpVadoli8OVXXjpz6tSH7YuLi6Spv1+oiLoDYrpuw+1GQkkl7t27f/OPW/Mzx6PvjgwNnYidPHni19PDH3/DGNt0ieJTr79xbCCbzfKdNa07oMqD5ILBwx6LY2FC6QGdaSGWy1GpymeGI2HLtm1h/cGa+/at6+83PX2g8+7C0o9dL75wpq9vMD81dSUPoFwpttPT00xisVhxdnYu2nSw6dWUoiy0P3Pk09VlVQcc0euRI5Lb5QVgF4vMBMDrukb31UgURQeAvfowsSK5XcH6SG3H1aux4+3trdWH2g5WXxr7csDn89Xatm1Oz8zMA3CKXHGfarSurtvT0NDWGIk09tyevxNjjKmqqmaTydR8Ipn8U1XVrKYxdfpG/JeqKl9/ONzWGgwerq4ksyOfGvFSibpFNZsWfroSu9vx/HOCXF0lS5IU5DhOyuXzj65NXZ94+52h87ZVVrhqObshshJyOWvv7+cDgYBHFGV/Oq+GzNKG91B7V31HZ0eI2LZzc3YuvbI4t+6pqSuKkmuDMwuZdDrNth1hr408K/j9mgSJyH63x7eaWHdZLM0BAC8Fy5G6Bq2klzbBkM9kahgQtyqvmzzG6Pja2lqRCYJLpFUugacCAJiWbRq2qkumqadSjcZuyONAlTmyVb82isZtiR+6bWCpvMvMnH+y2n+zYudJG/8CYSa0+xlxz44AAAAASUVORK5CYII=",
        "6": "iVBORw0KGgoAAAANSUhEUgAAABMAAAAZCAYAAADTyxWqAAAEMElEQVR42u2UW0wcVRzGv9m57DLsjWWRwu6yNQzQIgbsBow0xtTQBC9tU1qkoIlPpk8E+2CiUURNNG3pQ1980TSpIQZsY6IhNqlKFculRVtDkyKUlhYa2F12WXaY2dmd3Zk5PtAlhIv1xTf/yXk4yTm/833nn/8H/F//RVGEEIoQUI87yGwHALqori4wFy9OgKIoAgDt7e0mtarK+OL4cQ0A+VdKAoEAW1RUxANgAeTvP9D8ZCCwtwSAFQAXCLzKA6BXH/0HkCAIZpdLsPNud9HN8fGOUDh8SRTFm7HY8rWH8wu93/X3HwbgqK+vtz1ytiWQqqys5Kqrq53FpaW++/dne5RkUkomk5IoiguynIgqSlKSZTn829BQOwB7ff1B2yOFm4pubGy0A3D9Mni1M6Eocnw5Pvd174VzR48ee7vjxDsfTN+dGVNVVZJlZf7jT0/vBWBtbm7msuqYdaro4eFb7FM1dd5d5WUHKYD8cePPsddbX/segBlA4t69h4nu7k+aLGazIZTu9AG4tbjImzZ10+PxsBMTE3TzkY6qnByLL5PJKF+eO3+9unpPYUvrG2U5ORZmfPx2eHdF+SkAMTavULTu2GEZHBxOb7RoamhocADwfNXT+74syyuhUOhO34Vvz0ci0QeqqqZSqVRCFFfCk5NTvx5paWviOFuZINQUAII5azMrkZJlEw2Atdl4JwghDMOYD7zSeCidSWeGR0YuTU5N/06IQUpKfIGzZ06fEHbvypWkFcrv96x1cw2m5+oUAFrLGCYCGAzDWEKhxdmXXzrc/eK+fX011U9/PnBl8EdN0xJOp6Oqs/O9F8LhGX1n3RPMRhiwsgqNRKMSIURnWZYdHrk2Nj5+PVpRVctacgupk6fOjqZSKcVkMtG+Yk85ADPSaSbLycLIYjqqA8DVkbE5VVVTFEXBmee0AVBicXEplQjHvCUeC03TLCGEJJMJAwCryDK98c+IspDRCnwC6evtmZ5fCN6hKNC1tXvqPjt55jmXI5dtamrxfvThu4c4jjFrmpYZGBj8CwCTWlSNLQbbb/FVPFPM83zNsbY33wqFQjPJpCJJkhQJBkO3o9HYnKIocUVJSD8NXOkFmHqfTygtKKi0ZkWtGwURtMHDbs/nRkd+lh7MBe+Wl5XZLXwOn2Ox5AGGEVmKLfxw6XJ/S2vbNw5X0TLR9OUIn1Egiho2DKkJfj9nXUpbbfn57uDspAPQHM8+v7/YX+KzJRIJbWh4dFGMzIXd7lJF5xAxqUx8aWkqCWATbFWp18tZ43quy2W1axTsC/NhFtoKDTCGw12sO/NsihxbEQkxy7GYIwncWMu2reKDhiAw+cs0p3LE7KSJWedYmqIooklKWlX1NM9n1GAwmAagrw9JavukhQkImIAoDa9OgaYJZnMNYMIAkF2bLj02eTfst43rvwGMv9VFBYWcgAAAAABJRU5ErkJggg==",
        "7": "iVBORw0KGgoAAAANSUhEUgAAABEAAAAZCAYAAADXPsWXAAADLklEQVR42u2UzWsbVxTFz9NoNLIsS3JkxSONk0G2aR03pGSRpK5bu4sWCqUUUybLtCtnF7Jo/4EsDAk0i9KVF6EkLQS88zZ1VNeb0q4SbCE3IGkUJ65GsoQ0H9J8velmlFrCyi67HHiL++7j8OPewwPe6o2IDNSB1dVVhuO4QLvdHuwhFot5pmnS9fV1F4Dnnz4TBqLIQpY9AAwA1u/33lAALgAbEAkg2/6dF+wRiOIyK8tPuUql8n0oHD5nmbbtUZfpWRAECMeFApR61atXr93a2ZGbkiTZGxsbrm8ikdHRvSDQHInFEp/G42NXLMvq+EQAQGzbNuCBcVznkFL8BEBXFMUBgB4J3KpLwuFxNre9/TAU4v5SNTXo2m4IHohDbeeTpaWF5KmE0G7rjdJBkY1G0yFN0zp9A02n05Fk8kwGwDSAiwCWAXwJ4KvPv1i5Wa83ZE3TWg9+fXgXwLkLCwun/bm9woWmnSUjI4QKs7PB1GSaRGMTNDkhMF1D5X65//M3U1OZ2WpVka99e/2+azNHxGFbrZZiAqAB38MD8k6jEe/o9eeNfyu1KotwrfjP7osbN7/LzMxk513HcbYe7/wuF/deprNTXdNULH87J+aGgSiGs9nzkwDe3csXNg3DUEvl8tOz2fe+jiSE93l+NgXMh3rrDwyYeAC8z975mCmVduna7buXhQx/iVLqbD3ezlVKe88zAq95nmoAeacXtpPEzs1dSgKYKew/2zQMQy2X5Sfi9PmVREK4cIzi/60Mxn5ZkrhC4e/AnR9+XOQnU5cpdZ1Hue2cXNx9MSHwuuu2Oj7FUAXn5z84BSC7v/9sU9d1tVSWn0xNz60k+meBYSREkiQ2n/+T3rv3YEkQ0ouEEG8r98fWQbFwkDqTVodRBI+bFIsdEo3y7IcfXVnsds1m/eiosrZ2+7fR8UlDq7fbtVrKAmr0dV8BgShyEd0bFzMC32zUxzRN80w47bFoot5wtSYOD7snZYPpM2kJgQhrk4PKS9uG1WVDrBYZjbdIh6gdpTw0XEx/WYPJJ7xkMO6Mx+KmPUJ1ztINRUlawOHQXJATajIwcHr8F3tj+g8KWHQuepamuAAAAABJRU5ErkJggg==",
        "8": "iVBORw0KGgoAAAANSUhEUgAAABMAAAAZCAYAAADTyxWqAAAENElEQVR42u2UW2wUZRiG338Oe5jp7qzbbunS6a6lWyTb2qIbtSZoY0iNGEyIiZpgL/C0GpLipRFFETHGS281BiQGA4JGryRUILRQ2iLWBlqLW0sLdE/d6c7OYTvb3fm9gBbCIR4S7/xu/y9Pvv973+8F/q//ogillAAg/xoQj8f5np5PnQAcAHgAjp6eHmc8Huf/CZjt6HjODcAJwC3LzfXr1z+7Sm5urwcgAHDGYhsFAOxfQdloNFoFwLN371dPTE1f/nxOUfpUtTCiKEr/zOXLe/YfPPwUAO/1PvZuIKarq0sEIB367ocXCgVtxjRNTdcNZS6Xu6TrRs4wTU3TjNkjR3q3AJC6urpFAMxtpM7OTk4Kh30NDZGm2WTqpGEY88lkauK9nbs/evChda+99fb7u2Znk+OGbijpdGaotTW2RpLCvlgsxi9Ps7Twq1fdrDo9zd7X0hrkWK6WEJDzF8bP79r57mAmnbM/+fiDs+d+GRkBAcOyrL+lvb1eVadZNRBglna3PGICCYTDUX54oL+YV9Usy3JCOCTLkUhrzZWZcW1lQ7N/VWNjiOc4t6ZruRMnjuk1NSHH4vj4bSIQIOoIh6N1vCi2bXn59a1jY2OD+Xw+NTk5NdLXd+r7RGLynKrmUxMTE8NvbH1zGy8Ia0NrYkEg4lyajL0BC7AVd8nh4jnPmf7jdltbzBOJNDbU1gZCslzfLHk9fsM08z8dP3l6xzs7Bj0+f4FYroJhkAUga+MmnxBEIo4Vti1ZulV3ovfHD1dHmtZbllU4NTB0cnR0dOr+lpbQunUdnS6Xyzf5x6X+pzc8s93i6BUPw6iJRKIEgC5/87rM1V/s3RfXNG1e1/XswW++3QNgE+DaDGDTvn1ff6brekbTNHX/gcPbAFR3dXeLtwpAWJayALiwHLqXXiucGTw7A4BtaXuABcD2nz4zY9s2pZTacrCuEQBPLYu7Tc1sOU0A8KPnL6QJIYTatPLi5ucfX7v2YfHC6K9z0dZ21ysvdXdSSikhhPnt4u8pAHw2kyE3qXjNb4FAVGAYPWBZptzbe3R7NLr6MUpR1jQ9o+mFpChW1Ule7wqGEPZiYnLoyQ0bd9NFOk1rqjLZsTETgL18W2ZAYNyswC8sFPkDBw9NNEUiFZ/kFUVR8Hk9XplhGCanzCf7Tg0c27zl1S8LBS3FVUn5uUXThKqWccvVc36/X7Ad3ntKRavGVJOCFAjVPtrxSLVUJTp0vVgaGB5SlNRURpCCBu/y5tjFiqIoiSKAMgBKbjEu7/eXXBCIx+8SpWxecatzsxxQJgBH3dU1lZW+FcX5BUOlpq3Nz7uKwFgZgI075BEBwAWDQd40eafDQZw8X8XbDpshDKFlzShZVqXkdi9a6bRcAn6uLIFwl3BbimgGiLCQF25EzBWXDSSWAPRmo+JvxO+d3undmv8EjgvSSBMqMVwAAAAASUVORK5CYII=",
        "9": "iVBORw0KGgoAAAANSUhEUgAAABMAAAAZCAYAAADTyxWqAAAEJUlEQVR42u2UW0wcZRiG35nZ3ZnZnd1lZZcuQkHDobgVJFItJk231YKICJ4g1l54o8Qb6gHbK0lTjRb3wshFsdbU2mKsN6YEb1oMxog0trQeOUTZclpogGWWmdmZnWGZnfGCQuvaYGPinV/yJX/y/3nyvfn+9wX+r/+iCNM0CQDEvwY0NzdbW1paaADW1Q7YWlo66MbGRup2wQQAqqKuzg6ABmAvKrovp6qq8W7AsQmADQAbDAYZAOQ/wSyBYJAD4OzqOlM9ORX5JLoY+z4mCD8uLvJ9Y2NXQ/v3t94LgCsrK3NsBKSCq6CM3r6+l+JxeVZJJOJKIiEIojinapqYSCRkno8NtrUdfsjj8bgrKxvZW0kmCgtraLfbnfHCiy9X8rHYH7Is8zOzs8NH2kPtTU37Xv34xKdHo9HouKIk4hMTk91gmLzS0lIPELSkA8n6+nongMwvz/a8IcXjMUmS5t95NxQC0MC4svYBaDjb3dOlKAovCMLsm4feehpAZkVFnX0Ntq5ZFAkKAMMwbCZJgNR1PXnx0pU5t9tnKS4u1DiWJYeHRq+ZhmGSJGl/YFtFGQCbx8Na02EEIACAJRwO84ZhpqxWK733uaatohjlf718YUFW1eXdj+wuA0EYBEEQHOfwA2BMM7Yu03IdZg7NzaXcWXnUBx0dvzzx+GNTfr+voLpq16Pf9Q84IpHIZCBwz/3FRQXbl5eTks1mo2GABmDll5fJ9MlMXlF0r9O5EpmdWjr8dvuJaJSfYVmW2/7gtieffeap1pItxTuGhkZ+SCRUiSRJSlEVFQDBgbvxr9ZPM67UvJ/XdJVNnDp57PKpk8cOhUIdlYFASW7KTKUG+i+E+wcuLvR0n2k1DEOfnp6NAjBVVTX/BqupySPODY5oR0Lv3/lwcOfeuCzTBw629f90pf9bABwA8Wjn8Vq7nfUoiiKd7/1mDIC5qAs6APOvkwEAD0JTFL20dGudxUI5Pzv9Uf5rrQc+H5+Y0Rrqa0sa6mv3kARhuzo+8fNX3V+E84pKU9rc3Moa7CZPBmzl5eU+APnner9+T5ZlQVEUIRpdnIxEIr+JojivaaoyPR0Z3lNd97wjI6ssPz/gBwrptQVQN2BRUqVpystluj7s7JwqKNoie73eTDvLuFiWdWuaFh8ZHR185fWDx/t6z//u9+VJspwUVTWcBGAgzQZkdnY2I65Y3Rxj8S7MjDu4zM2bdu3c4ec4h218fEK8NNAXAVjZm3OXkIzHeUliFCCcXJNJpMePz+djTJN1Ou5wuYWY5BAXr1GADlhcRs7mvKRurEjqkiJJHiqBqan1qXALxxMAqNzcXGs8TtE0TdIWp91mmiZhWUnpS7qUZHVdi/p8SYyM6DeDsEFikqsdIJGvkEilCMwwBhA2rgOM9A3iNuI3/d7c6PGfConTVzMaSp8AAAAASUVORK5CYII=",
        "-": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAZCAYAAAA4/K6pAAABV0lEQVR42u2RP2rcQBTGf29mNGg3G/AGXGwbllzAB9gmV9gTbGX3aXwAXyGH2Cuk8QFcO4Qk4MbCGEchmYykkTSTwlqQY4MbV2E/+ODjvcf3/sEee/wXkKeCKSW13W4f5NbrdRKR+JyBGtiPNEAcqEf6kYECzNHR+8mH0+N3jaunddsqgDzL4myW+7Ozj18uLj5VQDc2AWC1WhlgstmcLL2vLpsm3FVVfVNV9U3TNHfe+8+bzckSmAy1AOyEOOcEMFfFdVaW5bcEv/quTQDaGBGR26viOgOMc64bpk8yWkXP529fpeQPQlJvBJkrRQ4QY1cndGkl/hCZ/izL73+GO6XdBAlIZV61s9/4bGq0hL6PSlmALJmQrHadD969rtpd/b9HFEAvFgvrrbV5rW3fdxpAa9PXeR+mIYSiKMKu+1NvlHuuFNwqluE+/9UmOIxwHsfd93gh/AVpa5h6MFAymAAAAABJRU5ErkJggg==",
        "°": "iVBORw0KGgoAAAANSUhEUgAAAA8AAAAZCAYAAADuWXTMAAACD0lEQVR42u2Ty2sTYRTFz+TxpZ/TtEmnPmJGp7SBYEJWIyW1QRHFdiFKF0VwJVKy6Na1dCOIuHEdCbWrgpQa0P4LblOkBMSALSQmTTKZJDOTNK/5XNTEQNPiVuhZ33N/3HvPBc41KI4xxgHgTiuwDTNFo1Gbqqocx3HdQGDZGom4WSwW6wBgZ9EsknRnBIADwOji4pIIYAwAEcNhCsByqjF8XMDHNzYihWJxu15v7JXL6s7Wp88LAEZl+eGFoQ1kWbYLguBcWVkNVirVpGHUK/v7B1913Shqmv5jbe3VrCAIzkBgmfRpvTk9smxXFAWPlx7dpZT6txNfNqempNex+Id1Quze+w/uLSiKwgWDF0lviX2zJZ+3AiAmM3nGTK5QKDYAtH9lcw3TZDDNLg/AoWlVS8/c33Y6XWWUUsfHza292/NzpefPnj6Zn7vpm5mZDnU6HSOR2NmllJJa7efRifNAkkau+f1XAQTfvH33IpvNpXRdL+dy+fT7+PpLACGvLySKokh75IEAyPbx8RJPnPxkMZNyeqUbnlvh2UvJ3W9K+nsyO+md1lpaS6nVxnQg1QbABtNjgSQRZ7nNuy67XflcibaNQ87Ou9n1K56jw7pacVmtRiaTaQIwMSR6VsBnm5iAgxA4CLHZms1Wt9VCU1W7TeCgDaD7d9Yh8TxuEhgIQ8r8QzP/+THOAJzr/9JvIHPEqv/RpuwAAAAASUVORK5CYII=",
    },
    55: {
        "0": "iVBORw0KGgoAAAANSUhEUgAAABYAAAAfCAYAAADjuz3zAAAFT0lEQVR42u1VWW8bVRg9997xzHiNlzghbdo4TUqKUxRaI5AqRCiL2EpbURzE8sADEuKlINEXhBC7gAcEPwCxiUUCiaVQilCrlpLuFBCIQKhLaXGaOLYzq2fGnuXykCaK0hYQDzxxpE8jfffOmTNn5p4P+B//YzHI360Xi0Waz+dZOp0mADAzM8MHBwf9kZGRAAD/Nw9kxWIxDEACIAAQz5YAQCwWi+Hh4WHhQuLI+XsFYWBAksfHDwQPbdu2cmTLyLpMKpkDpdTU9ckDBw4f2rr1wR+RzQb5bLY1NjbmAQj+ipgUCgUBSEWOHdslHT167L6VK/vuZ4y1A6Cz23nAOcwzk1Mfbtp4xyuuayiUXuyUSl+0/soaoVC4vg1A+6Ej3zxjmg1TUZRJXdcrmq5XNE2bMg2jqijKRKNhNY4fP/GOLMvLhoaGkkAhdCFbaGHDhgiA9HMvvHy7pulTyoxSNgyt+sMPP+579LEnnt768LbHv9q3f7thGNO1Wu20aZr6J5/ueARAZuPGjfHZtzoX7Kqrbk0BWPbTT7+8bxiGouta5edfxg/K0eS9AEaA0J0A7tiz9+uPTdOsqao6XS5PHO7sXrE60d2dLhQKoXmVc972998kjI7uoNfduKkvk0mv8X3fIYTS1996Z5fTUPXcwFpt+YpVNTGcbD351PO7bduxAHjRaKT3wQceWKOXy7Srq2vejnnpvb2+AEC4dv3VKyUplCSEEF03Zj75+PPfZDlbazS0E5qpnUxlslOj+/aUK5XKHwJjAmNUHLp08BIAkue1CYuJCWMdDEBoWffSJYwxgVJKNU1TS6Xx6UgyqThBSEETSjQeVXzfnqlUqlVCCQUIz7SnlgCQVbV6LrEtmRSAIMtyjBACQkCcVsvyW4YRb4vYEV9xtHjgRAXRBmBajm1wDkoIuBgSYwBER7DYOVY0bZsCYEHgz/coIRyAFxIDryLLPsoJX5bDHgAXs2sghHAe8Nl7fZ8s/niAPnsxDNMB55xzcEmSwoIQY/aMjZ75jRYA0HgsHgHAOQdp2La9+HDME9t2MwCA306eqvlB4AVBECQS8fSqoTWJer1OnbY2hm6dTU62GBCWO9rTndz3AwJg6kylCsBPMMYXE3PHcX1IEt+9e2/Zsm0DQBCLRtvvGdm8ynEUekVPPjbcd1m0Vjsl3LZ50/Jstj3nc+66nucd+fa7kwACTYO3WDnp6uqK9AwM5QCs23/wyM5Go1FXVXW6VDqxP57KrgPQfbbyhw8fed8wjLqmaZVS6cT3qfalNyey3f3ZbD42J1aYY55MpbweiE4oFGq89sZbX7704rNrOeduR0dm4Oih/c/u3bP3I8uym8PDwzf09eXWu67bkCUpsWPnrl1KbaI6OHh50zSr3vmCiKXT/YmuntWrAFzz7nsfvGZZlq5p6hlVVauKqtYURanqulZXFGXCsW1jdPTgTsYit8wd6bNBNEu20A67I46w1UJbW7v45huvns6t6G/2rejtlWVZCjFGGGOUUsI9L/C++np0z5aRu94W5MgUBLEaDpqGaf7qzileHHNCJpMJB4GUpNHYRfXyr6nLr1yfu+fuLflcT08HJYROVaZntn+2c3zH9g+Ox1NLFBqKVqjr1xUlZQHH3AsGPVAQ0umTYSCcSCSSmd/LEwl4qghgLmA8QG52Lc81rKZdhwNVWxq1MDbmLvT3AqMJQmdnp9igNByTklEpRCMEIREAWMA917Utx3Et3xetep01gb8fTQv7FMizzs56yHXjzPdbjMcDwhqiL4oxr1KxPKDkA/DP9yeQfzCtFxbOkiys/xZ/AkDTef0toPQQAAAAAElFTkSuQmCC",
        "1": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAfCAYAAADupU20AAACsElEQVR42u1VPUxTURT+7s975bWVSkUQBEFDiGHoQsLcxcTBEB0Y/FucXNhMiIMwahyYXB0wECUEZ38HGhk0gYAmJlYSUqkBBGtp3+tr33v3HQcoaQg8STS6eKabe3K/851zvnMu8N/+vbEg58jICE8mkzydTrPu7m5KJpOKMUaHAebnBwdDAOr2BJIARCCj3t5erb//xhEARl/fudMzM2+uplKz1+fnFy8PDd3tBHr0gYEBcUA6PTqAKIDYo4mJi+vrGynTtPKWZW3adjk//njqAgBjhx2rUqpGlqYZCiUS15qHh2/fbG9vu8I5C7muUwRAjHOZzX6JAghvLC/bqMkJAJgbj+uf5l7qz148GWlqPHaJyLcdx7WJCJxzCSJZ2LKiAOqixWJlhwHxKoCZy0kAESnlCc65WFn5+vne/dGH5XLF4pwJ3ydUKq4OQNq2zXerXQVQm5ssFIoJz/XsVGr2aSLR92B8fCrDORcACAB8X/HtyHHsTYFM01QNLa3+raE7o9OTY54w4k0nT7XGANrt+34aqDKg79GoW8oVi9OTY+kzZxN5RrSmXM8mAkOAdHYZIJPxCh0dpa6mPq9Q2VBe2fKELktEFKjWXQYAFDIZZ2lJ2fVC2IBTFpDur6TLa84EwAfmVDEcVgAOpXu+zx1xTaPDTiP/3XH+GwA12YiD27jvS+KkAPhE5BMROIS/jZgLBhDbRVR1uu5ommZomhYRBBaJRFwArmEYfgApsEK2nkWjUlOALoRYe/tufuH94ofU81evF76t/dgsN9bbhWzWC9qJMh7vCpd8s6GcXwsDMABUgFApFmvOb20dN4E5NwiAA11aLOYaTZ1HI9Lh0uHCr2yVLCGsUiaTcbZFF7yVOdAr0LYuW5RiqwCw2uABHxUAdai1XuNnNf2kP/qx/AQzyyPRpLmRlQAAAABJRU5ErkJggg==",
        "2": "iVBORw0KGgoAAAANSUhEUgAAABUAAAAfCAYAAAAIjIbwAAAFHElEQVR42u1WW2xURRj+zm3vZ2/tst3uUpq2tBR6iZ6Q9kWWBylrrIkNLYEEfFBCItCYyJvRkMYHo2lM8BYkxAcNiYYgEi6CBBTxQpUFbLEUUtNSttvLbvecPWd3y+65jA9toQVL9cEn/ZPJP8lMZr7vm/n+GeD/+O8G9fjhffTOj0uZgMdDecfGKACwWCxGPB7Xu7q6CADyTzajOzo6TAiFrABYABwA02xmAVgikU4zAPrvLsgIra02ADar1Rs6cfp0e2/vjX0Dtwe7+/p+7/r6m/Nba2oaywHYGjZssANglmLMrF4ddgBwHjz4ycZEIvldJpOZVGRFVJRMWlYUMZPJJKamUpePHv2qHYB7dj6zqL7NzR1Wl8vlfvOtd55OpaQ/ZEVJpdPpeCaTSUiSFFcUJSFJ0pgsy0lZluOHDn26CYCrdYbZfSnY+ShVVTSl03l+a0dHJ8cxRbquZ3O5XObYsRNnrvf2jtevqS1ua3v+GZ53uBmGMW9oWb/H6fNd7+u7OwWEC8BFYwHKSCRiBuB5cWdnSzI5NZRKpWKiKI7u2vXqGwDaaM6zFUDbjh17XhNFcUwUxXgqJcZe7tz7HABvOBy2zGn7ADLLMgDI+vBTlTab1W+zWj2iJKU+OnDoVrBsVcEX8E0UBSrJl8dPjqbT8iTDMAxNU6ZgKOgHwJlMJuYR+teTSQJHgP31ytUhi4n7oFAoWGKj4xMWGxPXC1pKp3WtkM95lvlLeY7jrIQQous6GY9PaADYib82wWoTX1paBKAcwBoAAoCG4mDFSltxWaCxKVwOoOazw5+/qyjKlJxOjw8P3+ldXr6qxeMJlAUCgm2O/hxSAvTrDhKYdlRXU257EdE0ddowoI4nU/na2lomeunsvfc/PBB5NtKyRdO0aZPJ5Dh19tz5u8MDycbGZv23bFJfzLIsqqrMPp/P4fV6na4VK9x1TU1+AMu+OHJ0tyiKcVEU47lcTvr+0k8nwZgj/tCqOqcz5AUE7rEWBQSuoaHBXl0tFAMoOf/txdfTijIpiuJoNpsVf77cc87h8rV7/cEmT2nl8kAgYFvKsnRzc4fVVVbmARC6Er22X1EUURTFWC6XTV24cPG4yeRod7hL1vlClVUu1wr3kigFodUGwB0MVqzs7791WFEyaUmS4rlcTjx+4vRh0JbNofKajTX1zfVr14ZLBEGwLWHTZisAZ1vb5sahoeEziqzIqVQqlkgm73R37+8G0ArgGQD1AEoAmGeawM0vKvc7giBwIyPT5hde2lSz95Xd7/EOe10+r6bNZs5yZ2Tk9o8/XL7qdLscHMdN87xTcTr4rNvL61d+uXZm+/YtNwRBINFoVJ1/paiKigo2Gj1CP9Gw70neYV+Tz+clmqZZVVULoWCwatu2LXUAMQghFAEFCpTOsowtPjY5DqC/omIdFY1GNQDkvqMkyUwD4PIFjaUpirNYzHaKoqgZMoQYhqE+UIrAIIZBCK0pcsYEwCxJCe0Rm95UBg27fRl76vSpAUmU3pZl2UZR5JHiS1EUAQCaZjWXx5Xr6ekZsNv95pvKYOFhTSlAYJ3OCV6WE24g7wTgnT2IuftnzMsGgHsAJAAZni+VFcWtAP0qgAVImFAoZNJ1m93ptDryMMyaqnIAN2/ODEqKUgnDspoZdF6WpzMMk8vGYrECAP3h15SaQVXF+v0Kq6o8Q4ixgL5h6DP1kmYIRdGE4xR9YoLXgEFtFj1Z7ImmFsqyaJB5mfzrn4k/AaNPL5pdZMj/AAAAAElFTkSuQmCC",
        "3": "iVBORw0KGgoAAAANSUhEUgAAABYAAAAfCAYAAADjuz3zAAAFqklEQVR42u2VXWwbVRbH//fOnfFnPuw4TmhdTIhpISHUxA24QDe0TVG0CBUeIsqHgF1Vi1ZCiIetVitWCgHEsjzsVvu0CApaLbvdFaKlVfnQVoAqKJS0UfoBLR9taidOnKntGXs8tmfsOzM8NK1CIKp42SeOdDVXM9L//HTmnP8Bfo6fY2mQK30fHR0VANBgMEgAQFEUB4A9NjZmA7B/csJEIiEmkyMeABIAtvB0LdzFZDLpSSR+Iy4H92MvaTQ6KKXThwQA4ssv71rbvy7e7/f6Ox1CSFnX5VPHTxzfvv1XkwDMSDJpZ44cMa9ETyPJpAcItIyMPNSTSk2/rpXLM1q5rJR1XdN1XSuXdUXTyrMzs7P/eeqpHf0AmpPJpAcAXSwkLKbv6ekRuaJ4VvfFOl579ZW/hdoCwxbndUEQqGkYZc6tmigyxjm3fV7vjQO33jIwm5E/+ezMF5VV7ettRTl7mXpxFhKLxVzpdJr86dnnt7W2NCVrtVrOcRwcOPDegUcee3znw49u37l334F9jgOn0Wgofq+378knn3i0lE6zWKzNtVy92bXXJlrgcnXNzWUPVyoV3TSNysEPPtwDYCt1B7ZRd+gBAPe++/7B/+q6XigWi7mpqdRHANZEenqCwCC7LHbpkkgkyMTEFKLRmDs7L38jy7kqpWB79rzzeSjUWQ91rqxCkKSpM5p06sSpzOCG2wDAARwJEN28XhcAnfxAeGJiwm5rW2OXSpVqoj/+FwABAIy5QxY38vl8ft4A4BMkT3TT0J1xy+JckkTv2XNT3wCNRri9ncyfreMHwgCcgt9oNDUa+tXNN1FHbNgCpSyXz1v//tfbt4TbgldxzlsjqyJ3rFzRcR0hAkmlZ07v+P3T7/mDnVBmShw47SzXxwzRKAuWRanuolKzV/TMnftSkGX5leaWll/wBq/YNrcsy66Nj08eGR4e3gtQeUVXV8bUnGyh8HUVgLW0KwDAQvoa3td3ez2x+ipjVaijDoDUambVNMwS542KIDBKKWXxeG//4U8/fnjdunWuqlo0A4EWstzkkUWJbAAiAI/UtDJ8zy83raECjXhdrtYtWzZ23zW0ecjtdntFkfnPn585ePPNA7/rWB0tTJ8KloFD/HuoIyMjApAQd4yOrtj/7v8Gd7+5d/PfX319c/cNa3sB9AHsDsCzFcDWsedefFHTNFlRlJlisXRh7PmXRgAEFryFLP55pFzuZMCbzm3xZ+JbNm7Y5TiOzS2rPv7p0e3V4oXZQDiiGw0bxVyu4609+1O/ffzXVVEUXZQSsbu7KwpADIdNviDsXK7xmdpJAsD/z927S4Zhlkyz7lBCm+67756hbDZrnj5xVJ86PaEquenZBx4c6fZ4PH7HcSzHcezU+ZQBQJyfr5OlNSaIxaTrWUvwq68mgp+PHxu9sfeGYcMwSoQQcuzY5FuHPvn4iFW36cCtiYENt6+/VxRFkTEmFVRV3jR0946CfOGMO9qRk0+erC12OgL0SJ2xeLvP19G7fnDLtlRq+otatVpUVTWraZqiquqcoihzmqYpRVXN6rqeVxRV/sPTY38EkIjF+iJA1H0JdpG75eAiLaS52e/68uRxa2Jy8lw8vjbY1tbWLjKBCoxJoshEQqjt2LYzO5tNvfDCS//Y+dc/H+68uqdULJRU05wxLtEuabeY1NRU9fuCvvB8OhsC9OD9Dz523cY7N3SFQ6FWSinJF1Rt/Oix6V2vvfGtVVdyK6/pVdWKLlddVgmZjPljwheNPhJxFYuWz9PqbaWgQTnz7eL1hIXJagTCUaPZ4y/ma1XFT6q6LMvGpalbbjUJQIwFArabMcvjdvt9ksTcnEIEAIHaVp1btVqxXOWc1EpNtoFMpr5A6lxpS5OLCaKsvd3HODcEy1cXLja8YDPmtgqeCkcmwxco7Z+8/pecBQ/+3vn/xndgz5CB4gYkywAAAABJRU5ErkJggg==",
        "4": "iVBORw0KGgoAAAANSUhEUgAAABcAAAAfCAYAAAAMeVbNAAAEoklEQVR42u2WW2gcVRzGv/85c2ZmL9ltsm4uNG2MBKxBVAhIDMVUiEWLSH0ItpKXChZEkFq0ainG+lKLoK1SSkGlD+1DG2gltYLVVFNDrZaiYBtCjGmxm1uzJN3d2Z2ZnZlzfMilyUp6seBTDwzMMOd85zu/M9/5D3Cv3Wu32+hOOnd2drI1a9awwcHB+XGjo6PBzp075V2aaNUAGLPPHACbvddmL/ovzqmxsVFomibi8eqKXbvef9JXAVe+UpFYmfqx58zP2w4euNqaTMre3l7/TrGJ5ua1FQAS/QMDe2zbKVhWPm1Z+bRjO/nj3SdfBBBqb28PlZrVbiHOmtrawue+P8UOHjy8fsXy5R2OY6cBkFJKBZzLkdRYBED02jXYs+JqfvBNhZuajJGLF/Xn1m9c9ey6tVuDIJCMMQGAExEDQctZ+QgA0xLT/F8CS+JobNSAaHh8fDy6e1fn1pBp1Ggax8DgnxfzeTtDRBqBlOc5OgDhex6VYmFLcOarK+ojFy70su6vv3lpRe3yp5RSxcn01NiWLe9+xdgcTgUZSAaAZBDQ7TinxtZWs6/vpLb1rXceX93yxGYZBA6Uwoe7Pz46PPRXXtM0bSHbJbmWCtfV1enFTCZUXb0y+fprr77JGEWEEPrpH346dWD/3oH7H6gPK6XmQ0NES06ileDQKhsaIud7esSZvnObE4mKxwgo/n11ZHjTple+jcQqjWKxuCiNSikyDIMC378pFmpped4839ODTz7d3/bIw6s2Siltx3Wdt7e9dySXy+Q9RTk/CBYFxfN87rouD015DGhiCzeVLUihdunS79qGjk0NG9pfeIMIxBj4sWMnTnR3Hx2rq38wpDOh6UJoN5ZKSkppxmKxeCGiR6qqUvpCw3Oz0NMdHeHvDh0yjnQdf3ndM207XNfNMsYom81NETEGBgUJEIFFo5FyIiIAVCgUpoQQbGhoeF9LS/MX7e3t6OrqcgCoORfE02kOQOecDMaYYRiGSUS8qioZU4u3TLmua8/gVioej1cKIRLEeQ0AHUAwl9T5JWazWQWEaXx0Ip0aGf3DcdwiMZqJs1QAI5BSknGNV1dV1jFGjDFGo2Pjl2XgD1++ciUNRIyREdcuxcJQW2vc57Bl6Uw2CS+XBELlgOLzfRjnkJZcWf9Q+Jezp7eHQkaYc65t3/HBvs/2fvRrKLHiGoBRO6SmkUq5AOScc4VUlR+UTxfKk4lpnScCTzKLy0AoJRmgERPQc9ORaKKiIk6kpFJKKimlaZrMMAy7MlFpXZ+YtO1UWTAXsBviuBBMTzfaSW0ysJmRDzwhzMDnM9+yx0iEDNstxISumUKIsBAiQgQ9FisruK47YZLMZsqkg0y/XyoOABLo9yYnEQBwgQaWx+xBV+uwckvqZpQVJybTlz//8vCeQPlRUzf9vrPnfjPLa6wgyFlIpYozOreuRKXvRDxeF3bgLHMzEyEAJoAiYNjRmrqsNSZzwFBx4Zlzs2JRemb4mWVw4tfN6ysfbfa0olsoMi7taavAmFWwkPJLx9AdFmoONDHUTmhVnscmGFMYK/eB/mAWx12JL0r1AjH1v/8U/QOmDf6DuJ/lGAAAAABJRU5ErkJggg==",
        "5": "iVBORw0KGgoAAAANSUhEUgAAABUAAAAfCAYAAAAIjIbwAAAFUElEQVR42u1VS2xUVRj+zjn3zn3M3M7cdkrbGaCAQOmQakhlYURBNIEELYREEiMhXYiYyMKFCwMhENQNiQviCwwRBK0LE5CwcFFeRjQiNDyKA2IbGJ3O9DEz987cmXbmPl10ppRCxI0r/ZOTnJzzn+98/zn//3/A//bfNfKwtd27d7NIJEIedVhVVXfTpk3Oo/woEPNNu5AH4JsxeADcPf9OfiY5ct88FuORTksXTp162gGbVS6V4cBkqHFhAPWoxxhz6tQQhtJDNzdu3369M7zG6ev7zKoBcVOQK1cyxOO+kBAMxZYu3SMKwlLHdcue6xKAeFMUPMDzPJvn+aAaqvsQiUR/+zPjvr4+OADcKv1Ji42NUYyVhYZQQ0OlXOFM0zQs0xynlLqUEsIYBaMUjFFwjBLGGCoTpgBALBR8dHr4NaakVGqkQNxXryoqALl6ITn//YXebC5X4DiO81wXAOB6xFXVoHNn8M5lWZbFgYFB42GgCIeLNJEAU0JBxfPgI4TAdhzrnR17zt+49nO2GrxddTcBZABocmOrFy/dtR8Kaln1BABRA0GJMcIBgGM7dqFg2ABorGM55/MJuHq1X4OTzy9sf9K2XMssjBoT4wnVARLeA6C2ahIAJKQqPo7jGGOUTEyUiy+uWxPp7j66ItLS0sQYxcT4RPbGjV97u7o2Hpcbg+U5s+pdTevzJr9wBqhjWQQA/LIiEEJ423Zsv18K7t2zY6uiKGHXdR3HcRy/7J+9evVzywcHbz3e1fXSLkppJRZ7mcbj35AacO3XSAPCAICAEvABgG3bliAIsiAI4sDgnSu/XOo792cydcuD65hmRW9uaV5/9NhX2/v7+zkpoknTM4nOqCg7GmkWRVFUJEkKcBzHHTr0Rc/SWMdHK59d0dO+ZMn+s+d+6OV5Xq6Uy/n58+Zu2Nz9Rkff6dN04dq1XK2YauF7xeJdV5LqyY8XL/3u8/kOWlaFHxvLGrt37bwcaphjyXV+t5DLCq9ufq335o1LT4RCSiMhNLRuzQudXx450L9MUfiByay496a5XM6VJBk9Rz5P9Bw5+C0ABYAdnbu4UipbmULesNWG+vpU4rfG0dGRkXBYbXYclyhBfxMAQdNg1mpu6k1XrVpFc7lk8ezZM6vT6eEPkqn0ngs/Xdww9Mft9GNzWkpNqmJIslJwHGfcJ4ii58EjgGcY4w4AZvkns+c+piNVcE3TK8FQcLHrOOX2tkXq+o2vnDx5/OurVd/Slu5t86LRlvmWZVmEEHLlyvUhAKyYLE2lVa1L0ZbOTlG/OxqaH40s6P3uxMeBgL/J8zwYRjF55sy5Y7dv304uWLRwwZoXnt+iKIEwx3H80FDq7lMrVu7gCD/geYHRsbH4eK2pTIK3toptbcsiADr2vrdvp67rGcMwRjVNG9V1PZPN5pK6rmd0XRspGkYml8ultr351tsA39nWtiyC1laxRpJNJVN+IbHtDFWbov5TJ3pyhAmj7Uva5iqKEmCMUZ7nBUopCCHe8PBI8t339x0++Mn+iy2tMU3L5LXKyLwykHBnNmk6e/ZsIVdhwZDsb04l4mrDrPmR17d2t3d0xKJ+WRZLxeJE37XryQOfHo6XCqnhaHRxTrfzw2FRLCQSCbMW+kwdYk1NTaLhiko46K/XsnrI0FJCVUZI9ZClzGot+6WAbmTGcnV1zEin0xVgSh8eACVVxr5CARKniHJQkWW4THQ9lzLqOp5JKnkzO+4UWUlR3HIymawx9P5OTWuCxtCS4hvMOmbbExyCAPIAx0l2VirZSCbtKjv3n0j0zD0yrUd40wams/vX7S+aAk3WCjLoYAAAAABJRU5ErkJggg==",
        "6": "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",
        "7": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAfCAYAAADnTu3OAAAEG0lEQVR42u2V208cVRzHv+fMhd1lYZlZhpvGLggGlzZQViKJacAXn0j1oZAmNWliovXyUP0ffDDpgy+NPmh80aS6kIBNqzGGKiZWKRdtCkPR2spF6C6XZWf2OpdzfGDBBdlankyMJ5lMZs6c73zO93c5wP/jvz/I/hfRaFRIJBIUAFZWVkhDQwMvtVhRFDYwMMAA8BLiEanoJyIACYC875IKc4XvIhIAup+QhMNhSU+n6Rfvf/iUElSaDcPg3HUFxtjfdiEIglteWY68Za2cPnXquqZplq7rNgAu7gi2tfXK+uB7vO1Y69laTXvRshyjaP6vbRBQgDBREn2mYX63trb2k6q2EAAuAHdXMB7/QwQg2nlLJoQQQdgHxgEQENt2spxzmzHOzHSaAwikhS0X6CHAGHYJstlV5vV6y8bHp6YXF5flVDrFOQglhHAAoITAti0n0nm8MxCoUCmFmElnGADZI8sCkCI7xgMAX1pacny+an7mzMBXAMYBVBUCIBTubqSrp/bLq4MnGOOcEO4Oj1z5HgALCAEOjPE9QQHCkqpaHkUpC1CP7LfyOY/rEsklRPKKUuXCb7r3m2+vvdR5vOMZzrn9+8LinY7O7rcDqnqP54WVROJuqthDDujO5mY4J0nrbm7dYzJmC8znETRvmXfp3q/+/tNnn257srXTtu2MKIpll6LDo65lblYqzZn81n37AbkIum1FWK6vr/eFw111AFrGJyYvmaaZME0zPjM794PsrTqpPRJqr2hoCBZyEShOyKJYMgAOoDuadpQsLOjs3BtvHW15vOmE4zgZAPSz6Miold1aU8orDZ/r5oAp92HKUgx3d6sAQlNT05+YpplIpYyYrs/96K0IntS0UHt9/RPVQFguLmFaQoxGIn3ywq1b4iuvne9obAz12o6dAadCdOjz0ay5saYolQZjySygO6X820PX2tUVBBCamNimMwwjputzN7z+4POl6EoRkkikT17SdeHc62+2NzWFeh3bzlBKhaGRK6PZ1Eb80HTd3c+pAI5MTE5/bBjGlmEYsdu35yf8gZoXqrRQu78E3UGEJBLpk2dmrgsvv3q+vanxyLOu66YppeLQ8OVrqWQ8ptVVm+WHoBPae3qqANRPTv78UTJpbCaTyfvz879MBgp0Rd4dHM3ih/7+fuHm2JjzzoV3O1pbm/soJRBF0T9y+erXyWR8tUap2fGuZN7t6Xezs4CqqjRpGJlPB4cvbKyve3OWxS5e/OCGX60zVlPLhhkL2kCMPeyZIipKU3kicdcHwA+gAgDzq0fyTEAiU+YmsbycL1TTPxMCYIkgzT1WcYwGAl7BsvK2I0puZtPIMpbMZpZj9oPEDjz1tvtfWMCjhlBr2zRGKcdquQvccQptHocV3Ncnd1OD/ysH/Z95iuH3BkMwkwAAAABJRU5ErkJggg==",
        "8": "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",
        "9": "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",
        "-": "iVBORw0KGgoAAAANSUhEUgAAABIAAAAfCAYAAADqUJ2JAAABsElEQVR42u2SzWoTURiGn/Mzk5lM0+pECNQgLuKmdpe9gW5dCO5EXOcyei3egVegpBtXcVEKdlEUFy7SkJRMMzNxzsw5LhxKDKEbV0Ie+Dhwzsf7/ZwXduzYseOfENvuTk8/qTg+V1/mc7Efxw4gmc/FU57bw8MbNxwOK8DeJyzp9RqAqiMAmnWEgPen+F3OXSN6vZPBYOCPRpfq4uLrm71W8zhLs8o5p6x1QilV+b4nQFy/fvf2/fnnqwQwQLUpJI058GCi2+34VRw/eGnKcolDAQiBlVL6RWG+hzb6AOT9fr8aj8ebQgORegsFhMsszZvN8MYURYZA1glOa62LwiR5njYAlee5qMdz68tWcdyLrF0+fHFy8qzhed1lmkW4SgMIKW0QBJnW+vrj2dmlWVbTxeJHWo/3169Jut1GZPxWOvnWAvYh2APn1SssYZUBSfPRk9tI5LfT6XQFlJtCAtCdTseX8iCUUSMwxcr3rSedc8KoslLaK0P0arH4mc9ms1+1iN3mIwFIjo4USaI6xkhr2wJAypmbeJ4lCCxXjysY2XUviXuMuu3NbZw7/mt+A94WpyyuknRdAAAAAElFTkSuQmCC",
        "°": "iVBORw0KGgoAAAANSUhEUgAAABIAAAAfCAYAAADqUJ2JAAACoUlEQVR42u2T30tTYRzGn/NjZzv+Onls6EQ2pKFzYRdNDKw4FgndV9RFYBQUXkhEV12J/4SBN9GNEd0EjZWs/AUFpicxSyFD7aSyTLcz2/tu5+zH6cJNNNaiy8Ln7n0f3g/P9+H9Agf698SU8vr6+pjOzk4WAMbGxnL9/f0WAOtv4Fx3d7cDgJA/MwCE/B33hwAFiML7/UoFAPFGz+2W8Mj4hZejoxd7797zAxB3vICtFIwBwDc3d1QCkCenpnp1Pf6RUrpJk8lNPR5fUNWZOwBkr7e9CgD/Oxjb1XW1HID09FnoeiJBooTQrcjGxmIk8u0TIWSLEBoLhcI3AUiKcqkCAFuEo/Bud2u1JEmNX7SvYUqT23Mf5idOdCg9gfaTt2Zn349SSre11bWRqirnEbe7tRqKwu+mKIzl9a5xmjbHNR1tqxPsQi1gWUOPnkxMvhnfUt++jj14ODQGy8rZbbbaY8fb6jRtjvOuibvF74tW5nTymraUTRumAVjMGeVUU96yzp1VfGDAGGbaWFpezpU5nXw6vcAUKdov+AIBF4CWYHB4gFJKdF1fV9WZV9PTajgW09eSySR5PhweBOD3BU67AK+9WOG2hga/LMueFpersWtyajqUSCR00zCoaRqUEKKr6rthj6fpvFznaamv99UAsBUec3tJosgyWcHBEbrN3B8YnKuolCIp04wur2iLwWDoxZXL1x4bhrnBiWX69+z2DxCSLvx0Zv94Ab66eqnMskuHeJaXN9c/OwDY874hHXYb4JgoUroej3sJoGaKgfLl+3lZNh0sa5ZLUk05hNwOyGSNeHyL5HICiUaFFDCfAZArtbQsoLAezwqfSDhsmUyKAwCed2RFkWRWV4+kgfHsr8tbavnYIr61N8WBDvT/6yegFRubWeWpDAAAAABJRU5ErkJggg==",
    },
    66: {
        "0": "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",
        "1": "iVBORw0KGgoAAAANSUhEUgAAABIAAAAkCAYAAACE7WrnAAADB0lEQVR42u2VzWtcVRjGn/c9c8/cmTuZSQZJ/GgyghOKDYiQTbHIgKuuhcm2obhwoRQF/40ouhQEsykkIH6Ly4AulHbRRSKGoVg6NU0db+cmM/dO7j3nvC6ajGnJtFN0Idhnc8/i8jvP+3Ve4In+x6Jx/llbW+PNzU0CgIWFBVlaWrKPcwk3m01dq9V8AAxAHX4BIHfsPNIRNdBQ081pf3193QKoXF7/7CUASmstHrloeXl5MwyfHgBbGQA50UWjccGvVutlAOWVlQ9fu3Xr9696/f6dvb29nX4c3+2E4Y9TU8/OAjMB0FQ4ZnEIOXXqbH5j41OemalVf75y5eL8C/VlpbiUpmkMEYiISZKEAK6Uy9yfn7+eXr0Ki2NxUv38eS+OO97q6uor16799MmLp09fAkQ551ImKBEhZoZJjTaemrDW86Io4qP0DEFntNZh2PLOnXv1jVKpdDbLssjTutDtRrtZZg6YmQAH5yyzRd75RmVZNszxEBSGNgcg6McDy8wAEX/37fefX7j45sfOOUtEBLCICAGiIHJfoYYgYzICIH5BF3Z2drffevudD5rN178xmREiYhF5aK8cJVu2t68bf+oZ+uLLry+vvP9Rd+dmC6XKc2XmHI0q8UmOJJzI0pw/Eb/37qUfekn82/PzL+/2ovCmUpQ4J0xEMhYIN26YSRX3FxcX+xV/stM7GNwBkq7K5QbjjMEwNAC23W5Lu93OgDNcr5dNB8gzq7Hm6vi8CAALwABbplgcWADuUSGdBMID0McS/1vv0RPQPwB5nicAhJmdc+JExN2TOIDcqIYcJet5yvp5HeTzec1MXrFY8C2rjPqwXtWTR4I6nZJDEJi9/V649cuvG4CUWDH34qStxPbBqdE6kKOeo4esqVxlbq6U3I2fSvc7FQCTAByAbmV6rquM7oRhK743CaMdCQBXzLKDQjDZDWZnRQZ2QETC7JLbt/+MoiqlCOHGWZAEQNVqtdz+vqetTRVAonVg/qikGVotczibY21a+ru6jcPzhhyGKPhP6y9lDVoyWo/PqgAAAABJRU5ErkJggg==",
        "2": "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",
        "3": "iVBORw0KGgoAAAANSUhEUgAAABkAAAAkCAYAAAB8DZEQAAAHLUlEQVR42u1WW2wU5xX+/pmd2bnsrr1rr+01No4vELM4BGfrYhmBRYJTqEjVcElLSKM8pCR5oG2Uh6oPrYXSi2jTSJX60oemAik8AEVKRBMIJkEldQnUIEMK1CzYxuvLendndv+Z3Z2dnUsfWLd2Cimq+tBKOdJIo1+j/5zvnPN98wFfxBfxfx3kQb4ZHBxkgdWMoswSIA4A6EAHlJBi79+/3wbg/scF7N27l+vt3SUC4CqPBMAHQAbAA+CamprELfv2eQEw9yv6fkjY2LZt3pETJwgA8a2Db8ceXdPVUxUILOc8Htm2bUPTtOl4/NblHTt2XwCK6sDAADl9+rQBwHkQZGy0v98HILB//0/WTyUSxymls5RquVyOqpRShVKqaJqe1XR9fm4u+dHhI79/GkB1X1+fH4Dn342BicW2SQCqf/rzN5/MKMoNXddziqIkVFWd1nU9k8/nM/l8PpPNZmcURZmiVFMopcl3//D+iwCClUTskqqXtC4a5bgsFeub6xp+eeDAG7IktpummfV4PIJplo3R0SufXLly5fJ8an6mOhgKioIQME0zzzAMtywS+fK8Uhj+49mhdENvr5ObnLTvOZ+BgedkAKHfHTz8MqU0k06nJ1RVnZ2Zmb2xfeezrwHYBeAZAM/09G54+dat25c0TUul0+lJTdPp0NDZnwEIb9myJ1BZhLvtWdwqlnVZAFxPrLuP5/mA1+uVfD45OPTh2T8dP3Z4rH3VWjPS2qm2r4yZF8+fSx459s4ZhiEMwzAEcJ2acHAFAH82m/IsvtuzGEpcuQlBEPjx8YmbVMudzOsFSxAFzwcffHg5GAwrruvkGEJKnJfzS5JUm0gkNMdxbdd1CQAYhZIDgCt7S4uLX5LEjU9NWSGp1nnqqa3HAJyp8KEMj78Iy8yoaopWNscGIG5/+mvdIGBd13UIIczFkUvXAThMwePejycEiHLBoCGGQmKAZYlsWYQDT1xNzxs7t3+9qqO9LUBpzttY19AS6+n+akdbax9DiOP1en2jVz798+avbH2DF323HYOdU5R4vlLMv+wzA0Q99fUZzjAEzpHLbFt4uTA6er40NhYfbGpetrtklPIsy8iEENayrAKlVPl4+JMLr776/Y/KtjEu8fLkNDEySCRKFWIuncndw2vlZBI20F9CeJrla2UA8FiWJcGFxLJM2XEc03EcCyCMms2lL/3l8vT83ByVqkM6zzgmksIS1jP32uXBwUF31646N8p3uwH4AcCTUdWcqqrTiqLOm6ZpcDznY1nCtbe1dr3++g+/N3r1wkutD0V4yEBLyzLyedq1IHJu5Z0FIFTVLa/hPVwD6/FEPISpam6KiM9+c0f7jp3bt0miGHAcp+T1esNjN2+93b12zWAstjk/MjKkL8yEXZogxm7evFp+4aV9Lb3rN9Zv6NsQ7nrsS4FP/3rNNE3DKhZKhVKpYCRm580T7xy9Q3VzZmDzph4ArOs4ht8faJ1OqsOn3j+a7NiyxVbicWcJhP7+QQ8A4bUfDHZRSkco1W5omnZTUdRzsd6NjwjVDS2RSHR5uLmjPdy4Ym398s5tnFDzXDweH9F1LaUoylQul8v86te/eQVAuKIeZPFMSCp1lKmqqhJPnTzJGKUSA6DWth2ZZdkVT2zatMrIzlmrHlttR5rCWkNjPaXZVLKmrg5er+izbccBQAghbrFY4ADw+Txl7vFfifJd69bVA+i8cGHkiK5r2buapGWuX79xuqWjsxdABEAtgGUAet5779QhTdMyFZWenZ9P3Xly6/ZvAEJLNNrvWwCxePDcypWxqomJq+E9L3z78TcP/PhHhBDbcRyb4zgpo6q3x8fHz6RS6nzAJwVbW9vWRyJ1a2zbLtm2bcuyXP3x8PmhgSc2/eKhVd0zE9m5FGZniwDcJVLvujIbCEfkc2dOFFc8HGUeXfNINwCYplmURLF2WWNjb0d768bm5qZ1fr8cLpfLRULAyLLkH5+487dvPf/ib21iz8qsq6pT/gKQcj67XSjW+YlYKCNQU+M9fOitmVBNPV3VubLF5/MFGYYhruOYIMQCXJthGIbnOcG2HevixUvDu/c8f3DiTmLCXx3KFLVsrli8Yy4w/rM8YcPhqGjbuWpekiNzibFQ5+qe5u9+55VY99qu9lAwGOQ4ji+Xyyalmnbz1u2p48fevXr06KExwVerhsK1ST2jpykN6MC18gLryT2Mhaem5mHBdfMBMVBVm5xLVltGWgAgc3KdIAgCWzYMx8hnSoBdANhSU2ubZtpIG9lilgbZAiYn/4Hifm6FAP1sJDLGa4Dkc6tlSeL8pmtJeV3nyq7LcAQuJ3ktifcWraKbV0p5XbC5gtLAG7h2zVqc4PMsEakoMrugyLZY4kTbyzqOwzAM4xQY1vEYVpnnfeWUlLcwOVm+nx0iD+AwyT+TdjDoQMVEVjnAiLvoYve/bW3J/5zh/juJdV6i2V1j6wAAAABJRU5ErkJggg==",
        "4": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAkCAYAAACXOioTAAAFgUlEQVR42u1Wa2gcVRT+zr3z3uxu08RNorFr2/jaWl8RrQ+6fypWqUWrERGsqBUFFcUHPkBTxQeICFoRRUXRKmJREKz46gsrxMZardqgSW1TW5PdJE6y2Z3dmblzrz+61U0Ta1v9pZ5fd2aY+93vfuc75wD/x//xrw06nJ86OzsZAFb7bvny5ZKI5D92sEwmYwDQqofUatZUs/5bjFg6mzX6N2zg993XefRZZ82bPVYaU0xKiiWTMvLDoVtuubEnl2sIgW0hAHU4TFg6nbXmzp1bP3/+gmOHh0fWl0qeO1YoDBYKhQHP8woDudx7ABqy2WwdAL7/BtrB6djOU21arHvNt+ZXX79xt2WZp/t+ZZSIuFJKElHoFUscwLShId8F2n1gczThpAfDZsGCeqd7zRr2ymsrL22bdczlQRAUiKhWGyr7vgWgrlQqGMiUaX9Z/gqItbcvMru6vjOuuOq6ky668ILbpJQhETGlIPey2buFFBEHYEorYgiCSdqzA15ZJqMB406xOJh8+MF773QsKyWlDAGoT9eu/1RKKQFFRKSUUgSAK2lNmWAHAuLnTZ8Z27x5A1/9wcfXHHVUy/wgCEZty4qvXfvZ2pdffn2LruuWUuqgsuvPgFg222Ft3Lhau/+BR8475+wzrwvDcNwwjLpfBgb7li69ZnXrkS0OgIM26FRAlM5mjYGBb6xj55x65E03XnsX52SBCEIIv/Ohx94ulVyhGRo7FKtoU6SylvK0WPePP1pdm7pvnp5Mzqn4Fddx7MSbb7379srXXuoFr2NCiEMqN2xyls1yurvXsBdefPXizAnHXxaEwaht2/Gent4ty264/pPWdMZDVMwzTQ+VmlRZSClJ6TCkAzGiefM6jK6uVdqSJVedeMniC2+TkRScc7NUKrm333nPO/HE9FKszinYti11nU+4NyKQZVl6g2PrAPGqj9QUQO1auZw3W1tn1z/6+PI7HMdpDsNwnCmmPfHkMys/W//RbsAMfnAHfQD6yNDIBKAwjFSlUmFbt24iADrQJoC+cF/C7KNIHR0d1qpVq6ynnn1u0bKlVz8tROgRkRaGovzzz3t2cJ1zQ9cCzvUoCCpc41q8ubkpDUASES+Xy8VcbmhHQ+N09f13PS8sXHj++wtvvRUfrlgRAFC/M8rnwQGYTKp4FAkhJSRjKtQ0bhx/3OyTFaCUUqSUIsaYAiCFEGKvLkrath2bOXPGKZqmx3XT+BiA2ei6EYCwFojC0CcAxJimmaaZqH5jVTvKWnWVUgx7K4GoPoMxRpxzxjlj5UpgATCGh1UwSaPtxZ3Sthvoy6+27pwxY91Kr1jiRCAimqAFYwxCBKIxlao/84z2c6WUknOuu+7o4MaNn38RiyeMLzZ92es4jfquXbsr+zc+AtqMumYkioO7pgFBEkA9AGuK5qgDEIsWXznrjdefvyeKpDAMw+nt3b7ltNNOWQFgHMAvqdTMX/N5OQb0+7VXp4A+EVNNXqyplRobm2U5CiqRCHSlFKsWTCjOmcV1O7enL97ScoSjpJJSShlFKgKUVleX5E3HHOeVy14xLKgSsE1M5SOZy+V8pNORzPd6QeBoSkUTDC0dwRutFmd8fDThOLE2XdcTmq77uq47pmmaxeJYvn7My5eL5YLr/uQDiPZ5qRZIARDo74+GgKCmqf0RhQxLzWKBZVnSHXX7v93Wsy6o+GQYhpEbGu7R9dior1HRbWAVuBC1hqVDH8+qWv462ICgmACQqGbfaLJpxpgm7OGRkR+8KptDmhkwkXVfFFNNnt3SwONOWwRfeowxGXLluQMjhZFUFGBkclk/nAGSgCxvbd2ue56lR1HAAVKGERNDySBEX5/Yn81hT6q1QwmQre6xQVXrmsJ/In4DBCqDbNvGOVsAAAAASUVORK5CYII=",
        "5": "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",
        "6": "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",
        "7": "iVBORw0KGgoAAAANSUhEUgAAABcAAAAkCAYAAABixKGjAAAE8UlEQVR42u2W228UVRzHv+fM7KXtboe2s+xuS8ttabGJQAlCipDy0JgmQAjUxn/AmJgY4iVGEksQfFHjg+HREA0YUMAAMVWCcknrJWpcArRsCixQSumyl053dmZvcznHB7aklhZafDGG39PJmTnf88nvdn7AM3tm/wkjUzf27NlDAdCn0GJ79+5lM4kTAAIABoCX1mQWohyAXfqXltYcAMQJ4ba2NqF3aEj8bNeu+qZFS5ckFEWwbVtgjM14AaWUuwTB9nq9XFGS97q7u2/4/X4SDoctAHxCHE1NTc7e3l626cWNnU2NofdNw9A4J+JjmSlAOCyHw1EZiycOjYyMvNva2uoKh8P2ZHE6PJwVATiVlOKyFluGZVlmyUXTB4sQUvpqU0rM8bFxJwApFsvlJ9z5kCyf1ykA0WbMTSkpFwRqCYLwD5dwzshErE3TNAkhpVhxyphdAaA8L+jGI+KR5A2rurpOPPDFwb7evr50Op1xk9LpSbScUopiMW+989bOTr9Prjdt2wIHbt6+HZ+aZRPiLBkxTE/ALh498uV1AHEAEgDXpAMUKHMDefbqa28sl+WaWtO2DVEUXGOKMtq9+4NfPJ4amhpKW1OzBUDU9pJg1tvYyMtEr1ks5DTRFgTOGeUOTmyLOKiDSun7o9Vv7nx9qyiKzkKhoAuCq/zMT+cvRK/1x5Y9v8bIJO6aU8U5ADsWixURq7KCwdGcZVm0wKoJ5zaxbZP6GvyeaP+fuU8+3b+uoaG+yTCMrMvlcicSyXv7Pvz4Z0kK5jMJRY/Ha0wgPpV8ohgiLBaD+SAoSQCgCxYscJgZ3V0u+co7d2zZSgjhADilxNFz+scLI3cG7y15bpWmJu7mgVsPi2g2JnR0dFQCCHx+4ODbmUxmXBlT7mqamrx16/Zlf+2iVyQ5uNrvXzIfCLkmV/WTeggJhULipWjU5fMtDLzUvqkLAAMBp1QUTvX8cD4+OjQqzw9kLEvNA1FrTtTt7e0SgMChw1+/p2UyaUVRhnVdS0ajNy9W+xq6JLlhWuonkZNQqEMcGBhyNixdXrdp44aXOWBxzglAhG9PfHdeSQ7HfH6fypiWewrqLglA8Ojxk7szmYyaUpRhTdNSg9eu/yVJgU5ZXtgSCIR8QLNzug5KH0fd3x92LWteWb9h/dodnHODPmgp5Njxk+dU9X68KuhTbVvNA5G5ZUhb27Z5AIInTvXs0zRNTaVSw7qupyKRwT/KPNXb5dpQSzDYKKN5euqZyEko1CEODv7uXLWmdfG6tau3M8aKlFICAEe+OXE2ryuJqop5qmWNFxCJWE9DXdvz/ZmPNE3LKIpyR9f1sYGBq785y+Zt89UuW+UJNsoz+XomchIKdYjh8Dmx5YX1C1e3rNxi23aWMUY45+zg4WNnjXw6WeWpUiuYmgfmRk27uro8AGouXry8v1gomLquJwyjmLt0+cqvglC+eX5d4wpvbW3Nk6in9hYAIH19fbxxxYpKTrhw6crVM/lCDm6Xy3noq6OnCeFxj8ubJlm1oM2CmjzipmDQLZsOKZUa9gKQAXgAmECZXumrU4hhjqmqnAXCcxYnQLNDkrLlNXVypWCyCouYDkEUrWzB0HNjuqb6nDlEo499X2ccigAICIVEn+p0GEZW5NymhAhMdRdMxGvMUhDZv5nE6IOhqE0E4CgNSHSWQ9L/wP4GqhBTCoGcy/oAAAAASUVORK5CYII=",
        "8": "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",
        "9": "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",
        "-": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAkCAYAAACJ8xqgAAABrElEQVR42u2Tz2sTQRTHv2/ezE627TZaAiEi2Yr9P/wHcs2f0L+jf4qevOSaqxcF74IKIgiF0FBzaDeb7I/MzI6HrjVZosWD4GE/8HgwvHm/H9DS0tLS8k+gv3yv8T9N/EMfqRbR0E1vHkDV0AAA2TAWiGMV41En7B2HmzxT1hqG93dOibxgrlRQWWXCfLmc5bPZzACw+zKk8XjcmUwm7sPHz+fPhk/Py3KTed8ISt7pQIc3N7dvTk+HF6PRqJpOp0Wd6Y4xlWUkAegiz58w85mUMgWBabdex8xHzldfABzNiyIHUP4qccthlqUCQGDMJiAiVkqQkkxyS5hICEHsnAsA6Hy1YuAF7e3h1dUnF56cqJevXr999/x9kiSpbgSF995H0aFJ0/XXbrcviu/GAXrvlAlxrA8LPl5ff4sAdGsJAHBtUwEwAJYAkl5vmCplkvl8ft9DaqwM9/t9TdHg4LGig6Jw2rGV3iu6G7LxwrILAtqUpc2zbLFaLBZlPWX/uz0UwJkcDNZsrRXOdXdKJmIv5W113ek4XF5aAG57D/90KQ9cy/2Ct7T8d/wAAIirO/rkLIIAAAAASUVORK5CYII=",
        "°": "iVBORw0KGgoAAAANSUhEUgAAABQAAAAkCAYAAACJ8xqgAAADU0lEQVR42u2VT2gcVRzHv+/Nzr/9P7s7azXbjS0t1W2SquNhJdUFDwU1VBDSXOxBQXpphUqFXjzkpkgDPQn+iVhFYcVSKPgf9FDT2nYbAra0GKqb2N1kw+7szJud/TszXhpNSmqsR9nv6cGDz+/Le9/3fUBffd2zyGb7+Xye6rpOAaBUKnmTk5MOAO+eB2maxmez4zIA3+3BBACXSqXk8fFxAQD9tzA6OJiTAAQARKenTz196VLhSGF27uiZM2f3A9gCIKBpY34A3OawXE5SFCUyMXHw4WJx4ZRpslvMsqqMsZppNZaWKpVv3pqaehJAeGRkJHCnU27deWYyfHSlKwvhcOyzT6anEon4s67rdCmlBIDnuQ5EQRwcHhoarbPWzMy5uXo2+4hXLBadvxytBeZ27xaKxTl68u03n48pylO9Xs8wTVN/74MPPz5x4uS7pXL5pus6tiSK2w698tLLhlEUeD4p3u08ub17n1MADF69ei3PGNN1XS8dfvXYGwBeAHBg6NHsoXK5fIMxVltc/ONndeDBPaHQA3FN0/gNHGp0ybrlAxAApRFCCOl0Os3vf/hxORpP+7fvesz/y+xFs26YNUopJZTIiVgyzJjBGYZBVyO4zqpfVgkAr1atVQHPkyQpePz1o4/XqwvGzRtXKq8dO/7QfUk15bquYzds89f56+2tW1O++TUM39/LgtfqaC4guF+cPnt+eCizD4Czf+yZsUJhdlu73Wrt3LljmAAcpZQ/N3PxQq9p2snkHm+xUPU2CjsXj+8KpVKZHQBG85+ffr/RaNQty1ppNBq6bdt1xthKs2mbP52/8FU4HNsX25LOpNNpZa2xdcFsJoNEajvEH1HFj6bf+S0UUfWBgfsVjlLS7XZbhmFWv/z6u28PTLz4KScIFSrIVeK0LMuyuqsO73zLPlXNSI5jRMVgKFleuB6CEFFzo0+ogiDTy7NXanqluByOpSzCcxWuy9dqtfkmgN7dgATQfPH471KTBIKqEopazA5Wl8o8AIRjiV4iGrPrdbvueS7TdakJXOsBcP+pbVZLgGeME0WRijzP8QDQ6XR77bbTkeVue3k51QEKzlrYZvVFgRwFVijQuB0v3gPmVyEb3iz5D53p9b+Rvvr6/+tPzg1mlMIZB9AAAAAASUVORK5CYII=",
    },
    88: {
        "0": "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",
        "1": "iVBORw0KGgoAAAANSUhEUgAAABYAAAAuCAYAAAAsnen7AAADjUlEQVR42u2WTWhcVRTH//fjvXfnIzNpE9MS0kS0aI1W0cGAUpiNG0GUgo2bQhaSiBbiQgTduBQEF+pCFCmIZJWKBqyWGlssQhEXSkFCFxPy0elgmskk7w15M3nv3ntcdBInMSWZiLs5cDaX+37vf+6559wDtK1tbbunsVb2Tk5O8p2Lw8PDFgAd6Oe5sTEnnx9RAAQAp+GyIUw21vetmAF5cfbsMW9iYoL6+/u9N99652EJ4Wmt4TiO7e4+FF258sv8+fOfrAHQAMxeKnk+P6JyueeyADKjr48/PTu38FUQVIu+HxR9PygGQXUxDGulqanvXgSg8iMjqlmo3E1l/kyP+vPqRbayEqYvXZp+ZWgo95rnuUfiOA637yVRLC1lAaTcUqm+Tdn2jTk5OLisrl24wMfeGB+am7v52alTz7wnBO+Moqi6MyxrLfeDtTQA5ftC7K44nxeYmfGI+rqu//rbyCMnHnpVcJ7VOq7S3ZwLxgDakf+oFnkAHGM0awZvKmZnep5ysLyMDz58//knTj72LiM4WusqETHXlQkhBLcWlrHt+bYwHADXOma7HQXb2JiVAJK1MMxaa2ra6JgxJpXyOoqlv2Y//+LLiTiO48Y3W7qJiO12u7bAvu8LAF4Y1iURkVJekojMxR9+/Pbko7mPp775usA5E/sthqbkdQIAua7LpZQdhcLczOjo+EfDL5/+3gAs09mTaKXCNpNHcUwGQGS1uXN5+uqnp196YVqIpO578HEU5+etMbazlXLdAl+/fSNOHz2uzp17+6cguPVzd+9AUiSSUa22oWECJTx5jGj/veWf67Zwv04duRmK9CHb25tzV6PV1dpGVSfUYQkgIyWPD6QYuGaWlrCB4x26VCszLDgEKHQ/4CgAhjFGBwE34DAoFJobCXecZy0A+i9g7JJ1K4RzoF7L/68XpA1ug9vgFkr6XgMNMWuJiOymbz15d51aBUNKlwBoN5HUnuemPc+Tm2AiUslkigDE8r7tPWUvMFUqVQvAlO+Uy7//ceOyNjoFgiWyTKmEnV9YXARgaqWSaVbO9nEUMpPp6yCXuqrl21kAXQDcxqxWSae7fEplK+tL3AcK0SZ8T8UAbJAy9aOUWusZfJKsjiNjmMM4N4rbWqVufF5fWV/HCQMUqJX5mAEQGBiQh6uOq5N1SdYyxjnJUOlKsh6jWNSNCKjVwZvt8OaImr1t/7a/ARDWmP/IRdzRAAAAAElFTkSuQmCC",
        "2": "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",
        "3": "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",
        "4": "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",
        "5": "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",
        "6": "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",
        "7": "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",
        "8": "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",
        "9": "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",
        "-": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAuCAYAAAAyVNlIAAAB50lEQVR42u2UTUtbQRSG33Pu3NxcvZqoaWNx0U0x4L7d5idkFXDnstCVPyH5J103azfdpQ0UoW5bCqIWYhFbMR/E3GTmzukmoVdrProszAPDDPP1znvmzAAOh8PhcDgc/wU0a0BEqFar0bIb1et1ASDLCHCqf9qeJ2QnhVLtmQIMQJVKpWB//6DYi+/CYfdOWc8+KsDMkgmCpLCeH70//nDdOjofAF9MWkSlF5TLZW42m2p392Xx8PDNW6W8Z8YkiYjwjAALkyeex3bn3fbr1tHBcbVaVY1GQ0/DlRagy8vQA5C96d3kjTE5Zm8dEEM0L0RWEiu4+vVzA0B4djYcAdCPOtB6SAB8PY5XtDaklGdFJFmQDCAi9Dr9FQDBMOrryfy/HPw5k7VMDF8ppay1suCSISJMTLQoTQl4kYmiwVquEO1UKpVXZmSeGGN43ubMbMMo7Lc+fvr87eLr+WYQdNvtdjx18FBVbW2VwoHt5+PbH2sANgCsznIKIAEQA7hFkOvltvOd7vfCADgxswQYe3tq82qcjZ7mVmF11uixL1axQOi+dRIiLcrP6AA8uh53Bl3fH+L0VKfTdMZDKzOeX6hiHHvG5OeGSKmO9X3ftttFA5wkk5PLwq9iiRd8754f1A6Hw/Ev/AatMcW2CXegaQAAAABJRU5ErkJggg==",
        "°": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAuCAYAAAAyVNlIAAAEdklEQVR42u2V328UVRTHv/Pj7nZm2d3u0nYplB8rtFYIRRTKtkiKxhqiTSSRpQoPNcYYTfwDeCFNDDEmoKQaNClRwwMG3ITEJ8HAA/FXjKlUG7BAhS2ltN3O3tn5ududmb0+tE22WLHEGF/2k8zLzZl7zrnnfM8BKlSo8J/DLdWQMcalUikeAJLJZInjOLaU/8R/CqCjo1dYtw4ix3ElAKW5c9LT08P7/X6vv7/fKzt/qMyERDIpAZAAyK27OuPv932cONZ3on3v3u4mAAEAUldXlwxAeJjX4ACI7e3tQQDBQ4cOPzl8Y+TDbJb+rGl6Wtf10WxWHUynRz89evyj3QBCra17QnOvsSQnwtzl1adPp5KUqsOGYRiqqmYopeOU0ru5XG7SNE1N0/Q733xz8U0A0Q1LdMInEkkpHA5HenvffS6rqmld1xVFUUY1LTdpWZZq25aqaVqGUjqay2mThmFkTp48dQBAtKMjuQwA/4Au6hA3b/aCQ0Pfha7fGOlbVR97uug4OUKIrOtGdnDwt18cx3FbtmzeUle7fFWx6NiEkICa04d3PbX7dc/LT8ViMWNgYMAF8Jcu4xKJhASg5rU33n4hS+mYqqrjmqZl0unRoR3tHW8B2A+ge+XqR169evXa94ZhKJTSMU3Tpt87+kEPgJrOzs5AeeAL0uHr6kQA4o7t25pEQVjGGPNEUSBfX7h0+acfLk+tb3oC8UcfL90bu2V8fuqLi3NRMp7nfZuaH2sG4GOsekEdynXAybbNAyA8z2SOm7fhSoqi2LLst8EzDR7zZDkUmZrK5D3P8+YvK4HJAHymqRX+NgNVne2i4eGbqud5DgdwjDE8+8zuLbY9U/hj+Ip+++avlm3rWnLf3hZCiG9W5KyUTo9l5/SwsCXLM3DdKpEQadnv168JB1/pbgsEAhHHcQv1sdrVz3e9WBeNLDe3bt1e986RI/t2trXu8TyvKAiCaFl583DvkTPTGWVSECRTVSeKixYZDQ3S+k3bVgPYfrzvxDHLMjVK6V1K6d1ZKaiTlNJ7pmmqqqqOU0rv2LZtnE2d+wxAW1NTSxyx2IIiL8gAeiNcMsFXh2ulc1+eUdp27go2Na7fxBhjruva80V1HGdGEARSVVUVvDI49GNy38unwzV1SjHvUmsqZAPTpcUcAJjginIcft5FSA6Sk/2f3GpoWGvF4+tWBgJSWBSJn4iiTxBFks8XjPPnL114Kdl9ViBVE0wQp+HqRj5/p1g+/LjF5lA0ukHyiBP1i2RFZnykOr6hZeXBA/sbm5sbYwIn8LdH00oq9dXNKwPfjkVq12hilW+yqDtZTauxgIUi4xYfdhtJJFKQgEJIDkeiWWUqXDAVX1lblyBWz6xZu8LQrUKW5ZmmaSQPjDj3j27uQRM1Fov5LIuXgkFJ9ocCEs/5CRjjPDbjzOhm3kTBljwvPz29Zub+yJey0bhZnWwU6utVsVgMCaWSw5dKHicIpOT3W+7ERMQFrs0vHPZvVia/iD0r+ypUqFChQoX/lz8BqY8eF0BT8WAAAAAASUVORK5CYII=",
    },
}


if __name__ == "__main__":
    try:
        executar_widget()
    except Exception:
        import traceback
        registar("[erro] o widget fechou com um erro; detalhes em erro.log")
        with open(CAMINHO_REGISTO_ERROS, "a", encoding="utf-8") as registo_erros:
            registo_erros.write(f"\n--- {datetime.datetime.now():%d/%m/%Y %H:%M:%S}\n")
            traceback.print_exc(file=registo_erros)
        raise
