package pt.luiscosta.tempo

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Uma versão publicada no GitHub, mais recente do que a instalada. */
data class VersaoDisponivel(val versao: String, val enderecoApk: String)

private const val ENDERECO_ULTIMA_VERSAO =
    "https://api.github.com/repos/luiscosta90/widget-tempo/releases/latest"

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

/** Descarrega o APK para a cache da app (o GitHub redireciona para outro servidor; seguimos à mão). */
suspend fun descarregarApk(context: Context, versaoDisponivel: VersaoDisponivel): File = withContext(Dispatchers.IO) {
    val pasta = File(context.cacheDir, "atualizacoes").apply { mkdirs() }
    pasta.listFiles()?.forEach { it.delete() }
    val ficheiroApk = File(pasta, "tempo_${versaoDisponivel.versao}.apk")
    var endereco = versaoDisponivel.enderecoApk
    repeat(5) {
        val ligacao = URL(endereco).openConnection() as HttpURLConnection
        ligacao.instanceFollowRedirects = false
        ligacao.connectTimeout = 15_000
        ligacao.readTimeout = 60_000
        ligacao.setRequestProperty("User-Agent", "TempoAndroid")
        val codigoResposta = ligacao.responseCode
        if (codigoResposta in 300..399) {
            endereco = ligacao.getHeaderField("Location") ?: error("Redirecionamento sem destino")
            ligacao.disconnect()
            return@repeat
        }
        if (codigoResposta != 200) error("Download falhou (código $codigoResposta)")
        ligacao.inputStream.use { entrada -> ficheiroApk.outputStream().use { saida -> entrada.copyTo(saida) } }
        ligacao.disconnect()
        return@withContext ficheiroApk
    }
    error("Demasiados redirecionamentos")
}

/** O Android só deixa instalar se o utilizador autorizou esta app como fonte (uma vez). */
fun podeInstalarAtualizacoes(context: Context): Boolean =
    Build.VERSION.SDK_INT < Build.VERSION_CODES.O || context.packageManager.canRequestPackageInstalls()

fun abrirAutorizacaoDeInstalacao(context: Context) {
    context.startActivity(
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    )
}

fun abrirInstalador(context: Context, ficheiroApk: File) {
    val enderecoPartilhado = FileProvider.getUriForFile(context, "${context.packageName}.ficheiros", ficheiroApk)
    context.startActivity(
        Intent(Intent.ACTION_VIEW)
            .setDataAndType(enderecoPartilhado, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
    )
}
