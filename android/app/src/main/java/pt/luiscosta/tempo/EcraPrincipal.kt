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
import androidx.compose.material3.lightColorScheme
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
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
            // Modo claro/escuro: começa como o do telemóvel; depois fica o que escolheres no interruptor
            val sistemaEscuro = isSystemInDarkTheme()
            var temaEscuro by remember { mutableStateOf(preferencias.getString("tema", null)?.let { it == "escuro" } ?: sistemaEscuro) }
            val mudarTema: (Boolean) -> Unit = { escuro ->
                temaEscuro = escuro
                preferencias.edit().putString("tema", if (escuro) "escuro" else "claro").apply()
            }
            val paleta = if (temaEscuro) PaletaEscura else PaletaClara
            val esquemaMaterial = if (temaEscuro) darkColorScheme(background = paleta.fundo, surface = paleta.fundo, primary = paleta.marca)
            else lightColorScheme(background = paleta.fundo, surface = paleta.fundo, primary = paleta.marca)
            // ícones da barra de estado escuros no modo claro (e claros no modo escuro)
            val vistaAtual = LocalView.current
            SideEffect {
                WindowCompat.getInsetsController(window, vistaAtual).isAppearanceLightStatusBars = !temaEscuro
                WindowCompat.getInsetsController(window, vistaAtual).isAppearanceLightNavigationBars = !temaEscuro
            }
            CompositionLocalProvider(LocalPaleta provides paleta) {
            MaterialTheme(colorScheme = esquemaMaterial) {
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
                            Ecra.Distritos -> EcraDistritos(
                                distritos = distritos,
                                aoEscolherDistrito = { distrito -> ecraAtual = Ecra.Concelhos(distrito) },
                                aoMudarTema = mudarTema,
                            )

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

                            is Ecra.PrevisaoDoLocal -> EcraPrevisao(
                                local = ecra.local,
                                aoMudarLocal = { ecraAtual = Ecra.Distritos },
                                aoMudarTema = mudarTema,
                            )
                        }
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
