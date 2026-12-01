package pt.luiscosta.tempo

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.sp

/** Ecrã principal da app. Versão 0.1: só confirma que a instalação funciona. */
class EcraPrincipal : ComponentActivity() {
    override fun onCreate(estadoGuardado: Bundle?) {
        super.onCreate(estadoGuardado)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                Surface(modifier = Modifier.fillMaxSize(), color = Color(0xFF1E2229)) {
                    Column(
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("☀️ Olá, Luís!", fontSize = 28.sp, color = Color(0xFFE8EAED))
                        Text(
                            "App do tempo — versão 0.1 (teste)",
                            fontSize = 16.sp,
                            color = Color(0xFF8B93A1),
                        )
                    }
                }
            }
        }
    }
}
