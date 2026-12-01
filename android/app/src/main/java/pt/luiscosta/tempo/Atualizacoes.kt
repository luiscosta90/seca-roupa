package pt.luiscosta.tempo

import android.content.Context
import android.content.Intent
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Uma versão publicada no GitHub, mais recente do que a instalada. */
data class VersaoDisponivel(val versao: String, val enderecoApk: String)

private const val ENDERECO_ULTIMA_VERSAO =
    "https://api.github.com/repos/luiscosta90/seca-roupa/releases/latest"
/** Download direto do APK mais recente (nome fixo publicado em cada versão). */
private const val ENDERECO_DOWNLOAD_ULTIMA_VERSAO =
    "https://github.com/luiscosta90/seca-roupa/releases/latest/download/seca-roupa.apk"

fun versaoInstalada(context: Context): String =
    context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "0"

/** "1.10" é mais recente do que "1.9": compara número a número. */
fun versaoEMaisRecente(versaoCandidata: String, versaoAtual: String): Boolean {
    val numerosCandidata = versaoCandidata.split(".").map { it.toIntOrNull() ?: 0 }
    val numerosAtual = versaoAtual.split(".").map { it.toIntOrNull() ?: 0 }
    for (posicao in 0 until maxOf(numerosCandidata.size, numerosAtual.size)) {
        val numeroCandidata = numerosCandidata.getOrElse(posicao) { 0 }
        val numeroAtual = numerosAtual.getOrElse(posicao) { 0 }
        if (numeroCandidata != numeroAtual) return numeroCandidata > numeroAtual
    }
    return false
}

/** Pergunta ao GitHub qual é a última versão; devolve-a só se for mais recente. Falhas são ignoradas. */
suspend fun procurarVersaoNova(context: Context): VersaoDisponivel? = withContext(Dispatchers.IO) {
    try {
        val ultimaVersao = JSONObject(pedirTexto(ENDERECO_ULTIMA_VERSAO))
        val versao = ultimaVersao.getString("tag_name").removePrefix("app-")
        val ficheiros = ultimaVersao.getJSONArray("assets")
        val enderecoApk = (0 until ficheiros.length()).map { ficheiros.getJSONObject(it) }
            .firstOrNull { it.getString("name").endsWith(".apk") }
            ?.getString("browser_download_url") ?: return@withContext null
        if (versaoEMaisRecente(versao, versaoInstalada(context))) VersaoDisponivel(versao, enderecoApk) else null
    } catch (erro: Exception) {
        null
    }
}

/**
 * Começa logo o download da versão nova no browser (sem passar pela página do GitHub). A app não descarrega nem instala APKs sozinha:
 * isso exigiria a permissão de instalar apps, que o Play Protect trata como sinal de malware.
 */
fun descarregarVersaoNova(context: Context) {
    context.startActivity(
        Intent(Intent.ACTION_VIEW, Uri.parse(ENDERECO_DOWNLOAD_ULTIMA_VERSAO)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    )
}
