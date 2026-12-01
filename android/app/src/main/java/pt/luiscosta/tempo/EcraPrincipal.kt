package pt.luiscosta.tempo

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier

/** Os três ecrãs da app. */
sealed interface Ecra {
    data object Distritos : Ecra
    data class Concelhos(val distrito: String) : Ecra
    data class PrevisaoDoLocal(val local: Local) : Ecra
}

class EcraPrincipal : ComponentActivity() {

    override fun onCreate(estadoGuardado: Bundle?) {
        super.onCreate(estadoGuardado)
        val preferencias = getSharedPreferences("tempo", Context.MODE_PRIVATE)
        val distritos = Localidades.distritos(this)

        setContent {
            MaterialTheme(colorScheme = darkColorScheme(background = CorFundo, surface = CorFundo)) {
                // Abre logo na previsão do último local escolhido, se houver
                val tarefasEmSegundoPlano = rememberCoroutineScope()
                var ecraAtual by remember { mutableStateOf<Ecra>(lerUltimoLocal(preferencias)?.let { Ecra.PrevisaoDoLocal(it) } ?: Ecra.Distritos) }

                // Voltar atrás: dos concelhos para os distritos; dos distritos para a previsão
                // do último local (se houver). Na previsão, "voltar" fecha a app.
                val ultimoLocalGuardado = lerUltimoLocal(preferencias)
                BackHandler(enabled = ecraAtual is Ecra.Concelhos ||
                    (ecraAtual is Ecra.Distritos && ultimoLocalGuardado != null)) {
                    ecraAtual = if (ecraAtual is Ecra.Concelhos || ultimoLocalGuardado == null) Ecra.Distritos
                    else Ecra.PrevisaoDoLocal(ultimoLocalGuardado)
                }

                Surface(color = CorFundo, modifier = Modifier.fillMaxSize()) {
                    androidx.compose.foundation.layout.Box(Modifier.fillMaxSize().safeDrawingPadding()) {
                        when (val ecra = ecraAtual) {
                            Ecra.Distritos -> EcraDistritos(distritos) { distrito ->
                                ecraAtual = Ecra.Concelhos(distrito)
                            }

                            is Ecra.Concelhos -> EcraConcelhos(
                                distrito = ecra.distrito,
                                concelhos = Localidades.concelhosDoDistrito(this@EcraPrincipal, ecra.distrito),
                                aoEscolherLocal = { local ->
                                    guardarUltimoLocal(preferencias, local)
                                    ecraAtual = Ecra.PrevisaoDoLocal(local)
                                },
                                aoEscolherConcelho = { concelho ->
                                    tarefasEmSegundoPlano.launch {
                                        val local = localizarSedeDoConcelho(concelho).comoLocal()
                                        guardarUltimoLocal(preferencias, local)
                                        ecraAtual = Ecra.PrevisaoDoLocal(local)
                                    }
                                },
                                aoVoltar = { ecraAtual = Ecra.Distritos },
                            )

                            is Ecra.PrevisaoDoLocal -> EcraPrevisao(ecra.local) { ecraAtual = Ecra.Distritos }
                        }
                    }
                }
            }
        }
    }
}

private fun guardarUltimoLocal(preferencias: android.content.SharedPreferences, local: Local) {
    preferencias.edit()
        .putString("nome", local.nome)
        .putString("descricao", local.descricao)
        .putString("latitude", local.latitude.toString())
        .putString("longitude", local.longitude.toString())
        .apply()
}

private fun lerUltimoLocal(preferencias: android.content.SharedPreferences): Local? {
    val nome = preferencias.getString("nome", null) ?: return null
    val latitude = preferencias.getString("latitude", null)?.toDoubleOrNull() ?: return null
    val longitude = preferencias.getString("longitude", null)?.toDoubleOrNull() ?: return null
    return Local(nome, preferencias.getString("descricao", "") ?: "", latitude, longitude)
}
