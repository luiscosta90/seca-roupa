"""Prepara a lista de concelhos usada pela app Android.
Para cada concelho do GeoAPI.pt, procura a sede do concelho na pesquisa da Open-Meteo
(mesmo concelho, tipo "localidade"), e usa essas coordenadas. Se não encontrar,
usa o centroide do concelho e marca-o para revisão.
Corre no GitHub Actions. Resultado: android/app/src/main/assets/concelhos.json"""
import json
import math
import time
import unicodedata
import urllib.parse
import urllib.request

CORRECOES_DE_NOME = {
    "Albergaria-a-velha": "Albergaria-a-Velha",
    "Alfândega da fé": "Alfândega da Fé",
    "Idanha-a-nova": "Idanha-a-Nova",
    "Proença-a-nova": "Proença-a-Nova",
    "Condeixa-a-nova": "Condeixa-a-Nova",
    "Montemor-o-velho": "Montemor-o-Velho",
    "Montemor-o-novo": "Montemor-o-Novo",
    "Lajes Das Flores": "Lajes das Flores",
    "Santa Cruz Das Flores": "Santa Cruz das Flores",
    "Figueiró Dos Vinhos": "Figueiró dos Vinhos",
    "Arruda Dos Vinhos": "Arruda dos Vinhos",
}
REGIAO_DAS_ILHAS = {
    "Ilha da Madeira": "Madeira", "Ilha de Porto Santo": "Madeira",
}  # todas as outras "Ilha ..." são Açores


def sem_acentos(texto):
    texto = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").lower().strip()


def distancia_km(lat1, lon1, lat2, lon2):
    raio = 6371
    dlat, dlon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return 2 * raio * math.asin(math.sqrt(a))


def procurar_sede(nome_concelho):
    parametros = urllib.parse.urlencode({"name": nome_concelho, "count": 20, "language": "pt",
                                         "countryCode": "PT"})
    url = f"https://geocoding-api.open-meteo.com/v1/search?{parametros}"
    for tentativa in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as resposta:
                resultados = json.loads(resposta.read().decode("utf-8")).get("results") or []
            break
        except Exception as erro:
            print(f"  tentativa {tentativa + 1} falhou ({nome_concelho}): {erro}")
            time.sleep(3 * (tentativa + 1))
    else:
        return None
    candidatos = [r for r in resultados
                  if sem_acentos(r.get("admin2")) == sem_acentos(nome_concelho)
                  and str(r.get("feature_code", "")).startswith("PPL")]
    if not candidatos:
        return None
    # preferir sedes administrativas (PPLA, PPLA2, PPLC) e depois a mais populosa
    candidatos.sort(key=lambda r: (not str(r["feature_code"]).startswith(("PPLA", "PPLC")),
                                   sem_acentos(r["name"]) != sem_acentos(nome_concelho),
                                   -(r.get("population") or 0)))
    return candidatos[0]


concelhos_geoapi = json.load(open("dados_brutos/concelhos.json", encoding="utf-8"))
distritos_geoapi = {d["distrito"]: d for d in
                    json.load(open("dados_brutos/geoapi_distritos.json", encoding="utf-8"))}
lista_final, para_rever = [], []
for concelho in concelhos_geoapi:
    nome = CORRECOES_DE_NOME.get(concelho["concelho"], concelho["concelho"])
    distrito = concelho["distrito_geoapi"]
    if distrito.startswith("Ilha"):
        distrito = REGIAO_DAS_ILHAS.get(distrito, "Açores")
    sede = procurar_sede(nome)
    if sede:
        latitude, longitude, origem = sede["latitude"], sede["longitude"], f"sede: {sede['name']}"
    else:
        latitude, longitude, origem = concelho["latitude"], concelho["longitude"], "GeoAPI (rever)"
        para_rever.append(nome)
    lista_final.append({"distrito": distrito, "concelho": nome,
                        "latitude": round(latitude, 4), "longitude": round(longitude, 4)})
    print(f"{distrito} / {nome}: {latitude:.4f}, {longitude:.4f}  [{origem}]")
    time.sleep(0.2)

lista_final.sort(key=lambda c: (sem_acentos(c["distrito"]), sem_acentos(c["concelho"])))
with open("android/app/src/main/assets/concelhos.json", "w", encoding="utf-8") as ficheiro:
    json.dump(lista_final, ficheiro, ensure_ascii=False, indent=1)
json.dump({"para_rever": para_rever}, open("dados_brutos/para_rever.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print(f"Total: {len(lista_final)}; para rever: {len(para_rever)} -> {para_rever}")
