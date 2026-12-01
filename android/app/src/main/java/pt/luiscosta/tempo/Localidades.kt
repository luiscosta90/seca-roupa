package pt.luiscosta.tempo

import android.content.Context
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.text.Collator
import java.text.Normalizer
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** Um sítio para o qual se pode pedir a previsão (concelho, freguesia ou localidade). */
data class Local(
    val nome: String,
    val descricao: String,
    val latitude: Double,
    val longitude: Double,
)

/** Um concelho da lista oficial (GeoAPI.pt), com as coordenadas da sede do concelho. */
data class Concelho(
    val distrito: String,
    val nome: String,
    val latitude: Double,
    val longitude: Double,
) {
    fun comoLocal() = Local(nome, "Concelho de $nome · $distrito", latitude, longitude)
}

object Localidades {
    private val ordemPortuguesa: Collator = Collator.getInstance(Locale("pt", "PT"))
    private val regioesAutonomas = setOf("Madeira", "Açores")
    private var concelhosCarregados: List<Concelho>? = null

    /** Lê a lista de concelhos guardada dentro da app (assets/concelhos.json). */
    fun todosOsConcelhos(contexto: Context): List<Concelho> {
        concelhosCarregados?.let { return it }
        val textoJson = contexto.assets.open("concelhos.json").bufferedReader(Charsets.UTF_8)
            .use { it.readText() }
        val listaJson = JSONArray(textoJson)
        val concelhos = (0 until listaJson.length()).map { posicao ->
            val concelhoJson = listaJson.getJSONObject(posicao)
            Concelho(
                distrito = concelhoJson.getString("distrito"),
                nome = concelhoJson.getString("concelho"),
                latitude = concelhoJson.getDouble("latitude"),
                longitude = concelhoJson.getDouble("longitude"),
            )
        }
        concelhosCarregados = concelhos
        return concelhos
    }

    /** Distritos por ordem alfabética, com a Madeira e os Açores no fim. */
    fun distritos(contexto: Context): List<String> =
        todosOsConcelhos(contexto).map { it.distrito }.distinct()
            .sortedWith(compareBy<String> { it in regioesAutonomas }.thenComparator { primeiro, segundo ->
                ordemPortuguesa.compare(primeiro, segundo)
            })

    fun concelhosDoDistrito(contexto: Context, distrito: String): List<Concelho> =
        todosOsConcelhos(contexto).filter { it.distrito == distrito }
            .sortedWith { primeiro, segundo -> ordemPortuguesa.compare(primeiro.nome, segundo.nome) }

    /** Nome que a pesquisa da Open-Meteo usa para cada distrito ou região. */
    private fun nomeDoDistritoNaPesquisa(distrito: String) =
        if (distrito in regioesAutonomas) distrito else "Distrito de $distrito"

    /**
     * Procura localidades e freguesias dentro do distrito escolhido, com a pesquisa
     * gratuita da Open-Meteo (dados GeoNames).
     */
    suspend fun procurarLocalidade(textoProcurado: String, distrito: String): List<Local> =
        withContext(Dispatchers.IO) {
            val endereco = "https://geocoding-api.open-meteo.com/v1/search?count=30&language=pt" +
                "&countryCode=PT&name=" + URLEncoder.encode(textoProcurado.trim(), "UTF-8")
            val resposta = JSONObject(pedirTexto(endereco))
            val resultados = resposta.optJSONArray("results") ?: return@withContext emptyList()
            val distritoNaPesquisa = nomeDoDistritoNaPesquisa(distrito)
            (0 until resultados.length()).map { resultados.getJSONObject(it) }
                .filter { it.optString("admin1") == distritoNaPesquisa }
                .map { resultado ->
                    val freguesia = resultado.optString("admin3")
                    val concelho = resultado.optString("admin2")
                    val descricao = listOf(freguesia, concelho).filter { it.isNotBlank() }
                        .distinct().joinToString(" · ")
                    Local(
                        nome = resultado.getString("name"),
                        descricao = descricao.ifBlank { distrito },
                        latitude = resultado.getDouble("latitude"),
                        longitude = resultado.getDouble("longitude"),
                    )
                }
        }
}

private fun semAcentos(texto: String): String =
    Normalizer.normalize(texto, Normalizer.Form.NFD).replace(Regex("\\p{Mn}+"), "").lowercase().trim()

/**
 * Procura a sede do concelho (a vila ou cidade principal) na pesquisa da Open-Meteo.
 * Se não a encontrar, ou não houver internet, devolve o concelho com as coordenadas
 * do GeoAPI.pt que vêm dentro da app.
 */
suspend fun localizarSedeDoConcelho(concelho: Concelho): Concelho = try {
    withContext(Dispatchers.IO) {
        val endereco = "https://geocoding-api.open-meteo.com/v1/search?count=20&language=pt" +
            "&countryCode=PT&name=" + URLEncoder.encode(concelho.nome, "UTF-8")
        val resultados = JSONObject(pedirTexto(endereco)).optJSONArray("results")
            ?: return@withContext concelho
        val candidatos = (0 until resultados.length()).map { resultados.getJSONObject(it) }
            .filter { semAcentos(it.optString("admin2")) == semAcentos(concelho.nome) }
            .filter { it.optString("feature_code").startsWith("PPL") }
            .sortedWith(
                compareBy<JSONObject>(
                    { !(it.optString("feature_code").startsWith("PPLA") || it.optString("feature_code") == "PPLC") },
                    { semAcentos(it.optString("name")) != semAcentos(concelho.nome) },
                    { -it.optLong("population", 0) },
                )
            )
        val sede = candidatos.firstOrNull() ?: return@withContext concelho
        concelho.copy(latitude = sede.getDouble("latitude"), longitude = sede.getDouble("longitude"))
    }
} catch (erro: Exception) {
    concelho
}

/** Pede um endereço da internet e devolve o texto da resposta (lança erro se falhar). */
fun pedirTexto(endereco: String): String {
    val ligacao = URL(endereco).openConnection() as HttpURLConnection
    ligacao.connectTimeout = 15_000
    ligacao.readTimeout = 20_000
    ligacao.setRequestProperty("User-Agent", "TempoAndroid/0.2")
    try {
        val codigoResposta = ligacao.responseCode
        if (codigoResposta != 200) error("O servidor respondeu com o código $codigoResposta")
        return ligacao.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
    } finally {
        ligacao.disconnect()
    }
}
