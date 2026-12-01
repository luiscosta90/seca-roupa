package pt.luiscosta.tempo

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.roundToInt
import kotlinx.coroutines.delay

// Cores iguais às do widget do PC
val CorFundo = Color(0xFF1E2229)
val CorFundoCartao = Color(0xFF262B33)
val CorFundoHoje = Color(0xFF2F3640)
val CorFundoSecagem = Color(0xFF4A4220)
val CorTexto = Color(0xFFE8EAED)
val CorTextoApagado = Color(0xFF8B93A1)
val CorLaranja = Color(0xFFF2A33A)
val CorAzul = Color(0xFF5CC8FF)
val CorVermelho = Color(0xFFFF7B72)

private val nomesDiasSemana = listOf("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")

fun nomeDoDia(data: LocalDate, hoje: LocalDate): String = when (data) {
    hoje -> "Hoje"
    hoje.plusDays(1) -> "Amanhã"
    else -> "${nomesDiasSemana[data.dayOfWeek.value - 1]} ${"%02d".format(data.dayOfMonth)}"
}

fun formatarNumero(valor: Double?, sufixo: String = ""): String =
    if (valor == null) "—" else "${valor.roundToInt()}$sufixo"

fun corDoVento(nos: Double?): Color = when {
    nos == null -> CorTextoApagado
    nos >= 22 -> CorVermelho
    nos >= 15 -> CorLaranja
    else -> CorAzul
}

@Composable
fun iconeDoTempo(nomeIcone: String) = painterResource(
    when (nomeIcone) {
        "sol" -> R.drawable.icone_sol
        "parcial" -> R.drawable.icone_parcial
        "aguaceiros" -> R.drawable.icone_aguaceiros
        "chuva" -> R.drawable.icone_chuva
        "trovoada" -> R.drawable.icone_trovoada
        "nevoeiro" -> R.drawable.icone_nevoeiro
        "neve" -> R.drawable.icone_neve
        "lua" -> R.drawable.icone_lua
        "lua_parcial" -> R.drawable.icone_lua_parcial
        else -> R.drawable.icone_nublado
    }
)

@Composable
private fun Cabecalho(titulo: String, subtitulo: String? = null, aoVoltar: (() -> Unit)? = null) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 12.dp),
    ) {
        if (aoVoltar != null) {
            TextButton(onClick = aoVoltar) { Text("‹", fontSize = 26.sp, color = CorTexto) }
        } else {
            Spacer(Modifier.width(12.dp))
        }
        Column {
            Text(titulo, fontSize = 22.sp, fontWeight = FontWeight.Bold, color = CorTexto)
            if (subtitulo != null) Text(subtitulo, fontSize = 13.sp, color = CorTextoApagado)
        }
    }
}

@Composable
private fun LinhaDeLista(texto: String, detalhe: String? = null, aoTocar: () -> Unit) {
    Column(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 3.dp)
            .clip(RoundedCornerShape(10.dp)).background(CorFundoCartao)
            .clickable(onClick = aoTocar).padding(horizontal = 16.dp, vertical = 14.dp),
    ) {
        Text(texto, fontSize = 17.sp, color = CorTexto)
        if (detalhe != null) Text(detalhe, fontSize = 13.sp, color = CorTextoApagado)
    }
}

// ------------------------------------------------------------------ ecrã 1: distritos

@Composable
fun EcraDistritos(distritos: List<String>, aoEscolherDistrito: (String) -> Unit) {
    Column(Modifier.fillMaxSize()) {
        Cabecalho("Onde queres ver o tempo?", "Escolhe o distrito ou a região")
        LazyColumn {
            items(distritos) { distrito -> LinhaDeLista(distrito) { aoEscolherDistrito(distrito) } }
            item { Spacer(Modifier.height(16.dp)) }
        }
    }
}

// ------------------------------------------------------------------ ecrã 2: concelhos e pesquisa

@Composable
fun EcraConcelhos(
    distrito: String,
    concelhos: List<Concelho>,
    aoEscolherLocal: (Local) -> Unit,
    aoEscolherConcelho: (Concelho) -> Unit,
    aoVoltar: () -> Unit,
) {
    var textoProcurado by remember { mutableStateOf("") }
    var localidadesEncontradas by remember { mutableStateOf<List<Local>>(emptyList()) }
    var aProcurar by remember { mutableStateOf(false) }

    // Procura freguesias e localidades na Open-Meteo, meio segundo depois de parar de escrever
    LaunchedEffect(textoProcurado) {
        if (textoProcurado.trim().length < 3) {
            localidadesEncontradas = emptyList()
            return@LaunchedEffect
        }
        delay(500)
        aProcurar = true
        localidadesEncontradas = try {
            Localidades.procurarLocalidade(textoProcurado, distrito)
        } catch (erro: Exception) {
            emptyList()
        }
        aProcurar = false
    }

    val concelhosFiltrados = concelhos.filter { it.nome.contains(textoProcurado.trim(), ignoreCase = true) }

    Column(Modifier.fillMaxSize()) {
        Cabecalho(distrito, "Escolhe o concelho ou procura uma freguesia", aoVoltar)
        OutlinedTextField(
            value = textoProcurado,
            onValueChange = { textoProcurado = it },
            placeholder = { Text("Procurar (ex.: Prior Velho)") },
            singleLine = true,
            colors = OutlinedTextFieldDefaults.colors(
                focusedTextColor = CorTexto, unfocusedTextColor = CorTexto,
                focusedBorderColor = CorAzul, unfocusedBorderColor = CorTextoApagado,
                cursorColor = CorAzul,
            ),
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp),
        )
        LazyColumn {
            if (aProcurar) {
                item { Text("A procurar…", color = CorTextoApagado, modifier = Modifier.padding(16.dp)) }
            }
            if (localidadesEncontradas.isNotEmpty()) {
                item { TituloSeccao("Localidades e freguesias") }
                items(localidadesEncontradas) { local ->
                    LinhaDeLista(local.nome, local.descricao) { aoEscolherLocal(local) }
                }
                item { TituloSeccao("Concelhos") }
            }
            items(concelhosFiltrados) { concelho ->
                LinhaDeLista(concelho.nome) { aoEscolherConcelho(concelho) }
            }
            item { Spacer(Modifier.height(16.dp)) }
        }
    }
}

@Composable
private fun TituloSeccao(texto: String) {
    Text(
        texto.uppercase(Locale("pt", "PT")), fontSize = 12.sp, color = CorTextoApagado,
        fontWeight = FontWeight.Bold, modifier = Modifier.padding(start = 16.dp, top = 12.dp, bottom = 4.dp),
    )
}

// ------------------------------------------------------------------ ecrã 3: previsão

@Composable
fun EcraPrevisao(local: Local, aoMudarLocal: () -> Unit) {
    var previsao by remember { mutableStateOf<Previsao?>(null) }
    var mensagemErro by remember { mutableStateOf<String?>(null) }
    var numeroDoPedido by remember { mutableIntStateOf(0) }
    var diaAberto by remember { mutableStateOf<LocalDate?>(null) }

    LaunchedEffect(local, numeroDoPedido) {
        mensagemErro = null
        try {
            previsao = obterPrevisao(local)
        } catch (erro: Exception) {
            mensagemErro = "Não consegui obter a previsão. Confirma a ligação à internet."
        }
    }

    Column(Modifier.fillMaxSize()) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.fillMaxWidth().padding(start = 20.dp, end = 8.dp, top = 12.dp),
        ) {
            Column(Modifier.weight(1f)) {
                Text("📍 ${local.nome}", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = CorTexto)
                Text(local.descricao, fontSize = 13.sp, color = CorTextoApagado)
            }
            TextButton(onClick = aoMudarLocal) { Text("Mudar", color = CorAzul) }
        }

        val previsaoAtual = previsao
        when {
            previsaoAtual == null && mensagemErro == null -> Box(
                Modifier.fillMaxSize(), contentAlignment = Alignment.Center,
            ) { CircularProgressIndicator(color = CorAzul) }

            previsaoAtual == null -> Column(
                Modifier.fillMaxSize().padding(24.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(mensagemErro ?: "", color = CorTexto, textAlign = TextAlign.Center)
                TextButton(onClick = { numeroDoPedido++ }) { Text("Tentar de novo", color = CorAzul) }
            }

            else -> LazyColumn {
                item { CartaoAgora(previsaoAtual) { numeroDoPedido++ } }
                itemsIndexed(previsaoAtual.dias) { indiceDia, dia ->
                    LinhaDoDia(
                        dia = dia,
                        hoje = previsaoAtual.obtidaEm.toLocalDate(),
                        melhorDiaSecagem = indiceDia == previsaoAtual.indiceMelhorDiaSecagem,
                        aberto = diaAberto == dia.data,
                        aoTocar = { diaAberto = if (diaAberto == dia.data) null else dia.data },
                    )
                }
                item { Legenda() }
            }
        }
    }
}

@Composable
private fun CartaoAgora(previsao: Previsao, aoAtualizar: () -> Unit) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)
            .clip(RoundedCornerShape(14.dp)).background(CorFundoCartao).padding(16.dp),
    ) {
        Image(iconeDoTempo(previsao.iconeAgora), contentDescription = previsao.descricaoAgora,
            modifier = Modifier.size(56.dp))
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text("Agora", fontSize = 13.sp, color = CorTextoApagado)
            Text(formatarNumero(previsao.temperaturaAgora, "°"), fontSize = 34.sp,
                fontWeight = FontWeight.Bold, color = CorTexto)
            Text(previsao.descricaoAgora, fontSize = 14.sp, color = CorTextoApagado)
        }
        Column(horizontalAlignment = Alignment.End) {
            TextButton(onClick = aoAtualizar) { Text("Atualizar", color = CorAzul) }
            Text("às ${previsao.obtidaEm.format(DateTimeFormatter.ofPattern("HH:mm"))}",
                fontSize = 12.sp, color = CorTextoApagado)
        }
    }
}

@Composable
private fun LinhaDoDia(
    dia: DiaPrevisto,
    hoje: LocalDate,
    melhorDiaSecagem: Boolean,
    aberto: Boolean,
    aoTocar: () -> Unit,
) {
    val corDeFundo = when {
        melhorDiaSecagem -> CorFundoSecagem
        dia.data == hoje -> CorFundoHoje
        else -> CorFundoCartao
    }
    Column(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(14.dp)).background(corDeFundo).clickable(onClick = aoTocar)
            .padding(horizontal = 14.dp, vertical = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1.4f)) {
                Text(nomeDoDia(dia.data, hoje), fontSize = 17.sp, fontWeight = FontWeight.Bold, color = CorTexto)
                Text(dia.descricao, fontSize = 12.sp, color = CorTextoApagado, maxLines = 1)
            }
            Image(iconeDoTempo(dia.icone), contentDescription = dia.descricao, modifier = Modifier.size(40.dp))
            Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(formatarNumero(dia.temperaturaMaxima, "°"), fontSize = 18.sp,
                    fontWeight = FontWeight.Bold, color = CorTexto)
                Text(formatarNumero(dia.temperaturaMinima, "°"), fontSize = 14.sp, color = CorTextoApagado)
            }
            Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(formatarNumero(dia.ventoNos), fontSize = 17.sp, fontWeight = FontWeight.Bold,
                        color = corDoVento(dia.ventoNos))
                    Text(" (${formatarNumero(dia.rajadaNos)})", fontSize = 13.sp, color = corDoVento(dia.rajadaNos))
                }
                Text(formatarNumero(dia.probabilidadeChuva, "%"), fontSize = 14.sp, color = CorAzul)
            }
        }
        if (melhorDiaSecagem && dia.secagem != null) {
            val potencial = "%.1f".format(Locale("pt", "PT"), dia.secagem.potencialMilimetros)
            Text(
                "👕 Melhor dia para secar roupa: das ${dia.secagem.horaInicio}h às ${dia.secagem.horaFim}h " +
                    "(potencial $potencial mm)",
                fontSize = 13.sp, color = Color(0xFFFFE08A), modifier = Modifier.padding(top = 6.dp),
            )
        }
        AnimatedVisibility(visible = aberto) {
            Column(Modifier.padding(top = 8.dp)) {
                if (dia.blocosQuatroHoras.isEmpty()) {
                    Text("Sem detalhe para este dia.", fontSize = 13.sp, color = CorTextoApagado)
                }
                dia.blocosQuatroHoras.forEach { bloco -> LinhaDoBloco(bloco) }
            }
        }
    }
}

@Composable
private fun LinhaDoBloco(bloco: BlocoQuatroHoras) {
    val corPrincipal = if (bloco.jaPassou) CorTextoApagado else CorTexto
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp),
    ) {
        Text("%02dh".format(bloco.horaInicio), fontSize = 14.sp, color = corPrincipal,
            fontWeight = FontWeight.Bold, modifier = Modifier.width(40.dp))
        Image(iconeDoTempo(bloco.icone), contentDescription = bloco.descricao, modifier = Modifier.size(28.dp))
        Text(formatarNumero(bloco.temperatura, "°"), fontSize = 14.sp, color = corPrincipal,
            textAlign = TextAlign.Center, modifier = Modifier.width(46.dp))
        Text(
            "${formatarNumero(bloco.ventoNos)} (${formatarNumero(bloco.rajadaNos)})",
            fontSize = 14.sp,
            color = if (bloco.jaPassou) CorTextoApagado else corDoVento(bloco.ventoNos),
            textAlign = TextAlign.Center, modifier = Modifier.weight(1f),
        )
        Text(formatarNumero(bloco.probabilidadeChuva, "%"), fontSize = 14.sp,
            color = if (bloco.jaPassou) CorTextoApagado else CorAzul,
            textAlign = TextAlign.Center, modifier = Modifier.width(48.dp))
        Text(
            if (bloco.chuvaMilimetros >= 0.1) "%.1f mm".format(Locale("pt", "PT"), bloco.chuvaMilimetros) else "—",
            fontSize = 13.sp, color = CorTextoApagado, textAlign = TextAlign.End,
            modifier = Modifier.width(56.dp),
        )
    }
}

@Composable
private fun Legenda() {
    Text(
        "Toca num dia para ver o detalhe de 4 em 4 horas.\n" +
            "Vento em nós: média máxima (rajada). Chuva: probabilidade máxima.\n" +
            "Dados: Open-Meteo.",
        fontSize = 12.sp, color = CorTextoApagado, textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 16.dp),
    )
}
