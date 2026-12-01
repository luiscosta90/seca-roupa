"""Recolhe do GeoAPI.pt todos os concelhos, com distrito (ou ilha) e coordenadas do centro.
Corre no GitHub Actions (tem acesso à internet). Resultado: dados_brutos/concelhos.json"""
import json
import time
import urllib.parse
import urllib.request

URL_BASE = "https://json.geoapi.pt"


def pedir_json(caminho):
    url = f"{URL_BASE}/{urllib.parse.quote(caminho)}?json=1"
    for tentativa in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as resposta:
                return json.loads(resposta.read().decode("utf-8"))
        except Exception as erro:
            print(f"  tentativa {tentativa + 1} falhou para {caminho}: {erro}")
            time.sleep(3 * (tentativa + 1))
    raise RuntimeError(f"não consegui obter {caminho}")


distritos = json.load(open("dados_brutos/geoapi_distritos.json", encoding="utf-8"))
concelhos = []
for distrito in distritos:
    nome_distrito = distrito["distrito"]
    lista = pedir_json(f"distrito/{nome_distrito}")
    for municipio in lista["municipios"]:
        detalhe = pedir_json(f"municipio/{municipio['nome']}")
        longitude, latitude = detalhe["geojson"]["properties"]["centros"]["centro"]
        concelhos.append({
            "distrito_geoapi": nome_distrito,
            "concelho": municipio["nome"],
            "codigo_ine": municipio.get("codigoine"),
            "latitude": round(latitude, 5),
            "longitude": round(longitude, 5),
        })
        print(f"{nome_distrito} / {municipio['nome']}: {latitude:.4f}, {longitude:.4f}")
        time.sleep(0.3)

json.dump(concelhos, open("dados_brutos/concelhos.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print(f"Total: {len(concelhos)} concelhos")
