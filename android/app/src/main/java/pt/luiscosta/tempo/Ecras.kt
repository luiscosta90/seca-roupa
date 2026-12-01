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
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.launch
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.graphics.Brush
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

/** Conjunto de cores da app. Há um modo escuro (igual ao widget do PC) e um modo claro. */
data class Paleta(
    val fundo: Color,
    val fundoCartao: Color,
    val fundoHoje: Color,
    val fundoSecagem: Color,
    val textoSecagem: Color,
    val texto: Color,
    val textoApagado: Color,
    val laranja: Color,
    val azul: Color,
    val vermelho: Color,
    val marca: Color,
    val escura: Boolean,
)

/** Cores do ícone: gradiente de pôr do sol, do âmbar ao coral. */
val CorMarcaAmbar = Color(0xFFFFC44D)
val CorMarcaCoral = Color(0xFFF46036)
val GradienteDaMarca = Brush.linearGradient(listOf(CorMarcaAmbar, CorMarcaCoral))

val PaletaEscura = Paleta(
    fundo = Color(0xFF17181C), fundoCartao = Color(0xFF222429), fundoHoje = Color(0xFF2B2C32),
    fundoSecagem = Color(0xFF3D2A22), textoSecagem = Color(0xFFFFB38A),
    texto = Color(0xFFEDEBE8), textoApagado = Color(0xFF8E8C94),
    laranja = Color(0xFFF2A33A), azul = Color(0xFF5CC8FF), vermelho = Color(0xFFFF7B72),
    marca = Color(0xFFFF7A4D), escura = true,
)

val PaletaClara = Paleta(
    fundo = Color(0xFFFAF6F1), fundoCartao = Color(0xFFFFFFFF), fundoHoje = Color(0xFFF3ECE4),
    fundoSecagem = Color(0xFFFFE9DC), textoSecagem = Color(0xFFC2410C),
    texto = Color(0xFF26211D), textoApagado = Color(0xFF7A7068),
    laranja = Color(0xFFC46F00), azul = Color(0xFF0A7BC2), vermelho = Color(0xFFCC3A30),
    marca = Color(0xFFF05A2A), escura = false,
)

/** A paleta em uso, disponível em qualquer ecrã. */
val LocalPaleta = staticCompositionLocalOf { PaletaEscura }

val CorFundo: Color @Composable get() = LocalPaleta.current.fundo
val CorFundoCartao: Color @Composable get() = LocalPaleta.current.fundoCartao
val CorFundoHoje: Color @Composable get() = LocalPaleta.current.fundoHoje
val CorFundoSecagem: Color @Composable get() = LocalPaleta.current.fundoSecagem
val CorTextoSecagem: Color @Composable get() = LocalPaleta.current.textoSecagem
val CorTexto: Color @Composable get() = LocalPaleta.current.texto
val CorTextoApagado: Color @Composable get() = LocalPaleta.current.textoApagado
val CorLaranja: Color @Composable get() = LocalPaleta.current.laranja
val CorAzul: Color @Composable get() = LocalPaleta.current.azul
val CorVermelho: Color @Composable get() = LocalPaleta.current.vermelho
val CorMarca: Color @Composable get() = LocalPaleta.current.marca

private val nomesDiasSemana = listOf("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")

fun nomeDoDia(data: LocalDate, hoje: LocalDate): String = when (data) {
    hoje -> "Hoje"
    hoje.plusDays(1) -> "Amanhã"
    else -> "${nomesDiasSemana[data.dayOfWeek.value - 1]} ${"%02d".format(data.dayOfMonth)}"
}

fun formatarNumero(valor: Double?, sufixo: String = ""): String =
    if (valor == null) "—" else "${valor.roundToInt()}$sufixo"

@Composable
fun corDoVento(kmh: Double?): Color = when {
    kmh == null -> CorTextoApagado
    kmh >= 40 -> CorVermelho
    kmh >= 28 -> CorLaranja
    else -> CorTexto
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

/** Interruptor claro/escuro: 🌙 ligado = modo escuro. */
@Composable
fun InterruptorTema(aoMudarTema: (Boolean) -> Unit) {
    val escura = LocalPaleta.current.escura
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(end = 4.dp)) {
        Text(if (escura) "🌙" else "☀️", fontSize = 16.sp)
        Switch(
            checked = escura,
            onCheckedChange = aoMudarTema,
            colors = SwitchDefaults.colors(
                checkedTrackColor = CorMarca, checkedThumbColor = Color.White,
                uncheckedTrackColor = CorTextoApagado.copy(alpha = 0.35f), uncheckedThumbColor = Color.White,
                uncheckedBorderColor = CorTextoApagado,
            ),
            modifier = Modifier.padding(start = 4.dp).scale(0.8f),
        )
    }
}

/** O ícone da app em pequeno, para dar identidade aos ecrãs. */
@Composable
fun Logotipo(modifier: Modifier = Modifier) {
    Box(
        modifier.size(40.dp).clip(RoundedCornerShape(12.dp)).background(GradienteDaMarca),
        contentAlignment = Alignment.Center,
    ) {
        Image(painterResource(R.drawable.icone_app_frente), contentDescription = null,
            modifier = Modifier.size(40.dp).scale(1.45f))
    }
}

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
fun EcraDistritos(
    distritos: List<String>,
    aoEscolherDistrito: (String) -> Unit,
    aoMudarTema: (Boolean) -> Unit,
) {
    Column(Modifier.fillMaxSize()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Logotipo(Modifier.padding(start = 20.dp))
            Box(Modifier.weight(1f)) { Cabecalho("Onde queres ver o tempo?", "Escolhe o distrito ou a região") }
            InterruptorTema(aoMudarTema)
        }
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
                focusedBorderColor = CorMarca, unfocusedBorderColor = CorTextoApagado,
                cursorColor = CorMarca,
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun EcraPrevisao(local: Local, aoMudarLocal: () -> Unit, aoMudarTema: (Boolean) -> Unit) {
    var previsao by remember { mutableStateOf<Previsao?>(null) }
    var mensagemErro by remember { mutableStateOf<String?>(null) }
    var numeroDoPedido by remember { mutableIntStateOf(0) }
    var diaAberto by remember { mutableStateOf<LocalDate?>(null) }
    var aAtualizar by remember { mutableStateOf(false) }
    val contexto = LocalContext.current
    var versaoNova by remember { mutableStateOf<VersaoDisponivel?>(null) }
    LaunchedEffect(Unit) { versaoNova = procurarVersaoNova(contexto) }

    LaunchedEffect(local, numeroDoPedido) {
        mensagemErro = null
        try {
            previsao = obterPrevisao(local)
        } catch (erro: Exception) {
            mensagemErro = "Não consegui obter a previsão. Confirma a ligação à internet."
        }
        aAtualizar = false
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
            InterruptorTema(aoMudarTema)
            TextButton(onClick = aoMudarLocal) { Text("Mudar", color = CorMarca, fontWeight = FontWeight.Bold) }
        }

        val previsaoAtual = previsao
        when {
            previsaoAtual == null && mensagemErro == null -> Box(
                Modifier.fillMaxSize(), contentAlignment = Alignment.Center,
            ) { CircularProgressIndicator(color = CorMarca) }

            previsaoAtual == null -> Column(
                Modifier.fillMaxSize().padding(24.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(mensagemErro ?: "", color = CorTexto, textAlign = TextAlign.Center)
                TextButton(onClick = { numeroDoPedido++ }) { Text("Tentar de novo", color = CorMarca) }
            }

            else -> PullToRefreshBox(
                isRefreshing = aAtualizar,
                onRefresh = { aAtualizar = true; numeroDoPedido++ },
                modifier = Modifier.fillMaxSize(),
            ) { LazyColumn(Modifier.fillMaxSize()) {
                versaoNova?.let { versao -> item { AvisoVersaoNova(versao) } }
                item { CartaoAgora(previsaoAtual) }
                item { CabecalhoTabelaDias() }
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
            } }
        }
    }
}

/** Aviso discreto de versão nova: descarrega do GitHub e abre o instalador do Android. */
@Composable
private fun AvisoVersaoNova(versaoDisponivel: VersaoDisponivel) {
    val contexto = LocalContext.current
    val ambito = rememberCoroutineScope()
    var estado by remember { mutableStateOf("Nova versão ${versaoDisponivel.versao} disponível") }
    var aDescarregar by remember { mutableStateOf(false) }
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(16.dp)).background(CorFundoSecagem)
            .padding(start = 16.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
    ) {
        Text("✨ $estado", fontSize = 14.sp, color = CorTextoSecagem, fontWeight = FontWeight.Bold,
            modifier = Modifier.weight(1f))
        TextButton(
            enabled = !aDescarregar,
            onClick = {
                if (!podeInstalarAtualizacoes(contexto)) {
                    estado = "Autoriza a instalação e volta a tocar"
                    abrirAutorizacaoDeInstalacao(contexto)
                    return@TextButton
                }
                aDescarregar = true
                estado = "A descarregar…"
                ambito.launch {
                    try {
                        val ficheiroApk = descarregarApk(contexto, versaoDisponivel)
                        estado = "Versão ${versaoDisponivel.versao} pronta a instalar"
                        abrirInstalador(contexto, ficheiroApk)
                    } catch (erro: Exception) {
                        estado = "Não consegui descarregar. Tenta outra vez"
                    }
                    aDescarregar = false
                }
            },
        ) { Text("Atualizar", color = CorMarca, fontWeight = FontWeight.Bold) }
    }
}

@Composable
private fun CartaoAgora(previsao: Previsao) {
    val branco = Color.White
    val hoje = previsao.obtidaEm.toLocalDate()
    val melhorDia = previsao.indiceMelhorDiaSecagem?.let { previsao.dias[it] }
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)
            .clip(RoundedCornerShape(22.dp)).background(GradienteDaMarca).padding(18.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Agora", fontSize = 14.sp, color = branco.copy(alpha = 0.85f))
                Text(formatarNumero(previsao.temperaturaAgora, "°"), fontSize = 48.sp,
                    fontWeight = FontWeight.Bold, color = branco)
            }
            Image(iconeDoTempo(previsao.iconeAgora), contentDescription = previsao.descricaoAgora,
                modifier = Modifier.size(72.dp))
        }
        Spacer(Modifier.height(10.dp))
        Box(Modifier.fillMaxWidth().height(1.dp).background(branco.copy(alpha = 0.3f)))
        Spacer(Modifier.height(10.dp))
        val secagem = melhorDia?.secagem
        Text(
            if (melhorDia != null && secagem != null)
                "👕 Melhor dia para secar roupa: ${nomeDoDia(melhorDia.data, hoje)} · " +
                    "${Math.round(secagem.score)}/10 · ${secagem.horaInicio}h–${secagem.horaFim}h"
            else "👕 Sem bons dias para secar roupa nos próximos 5 dias",
            fontSize = 14.sp, fontWeight = FontWeight.Bold, color = branco,
        )
        Text("Atualizado às ${previsao.obtidaEm.format(DateTimeFormatter.ofPattern("HH:mm"))}",
            fontSize = 12.sp, color = branco.copy(alpha = 0.8f), modifier = Modifier.padding(top = 2.dp))
    }
}

// Larguras das colunas da tabela dos dias (iguais no cabeçalho e nas linhas)
private const val PESO_COLUNA_DIA = 1.3f
private const val PESO_COLUNA_ICONE_E_TEMPERATURA = 1.2f
private val TAMANHO_ICONE_DO_DIA = 58.dp
private const val PESO_COLUNA_VENTO = 1.1f
private const val PESO_COLUNA_CHUVA = 0.8f
private const val PESO_COLUNA_SECAGEM = 0.8f

/** Cabeçalho da tabela dos 5 dias. */
@Composable
private fun CabecalhoTabelaDias() {
    @Composable
    fun Titulo(texto: String, modifier: Modifier, alinhamento: TextAlign = TextAlign.Center) =
        Text(texto, fontSize = 11.sp, color = CorTextoApagado, fontWeight = FontWeight.Bold,
            textAlign = alinhamento, modifier = modifier)
    Row(
        verticalAlignment = Alignment.Bottom,
        modifier = Modifier.fillMaxWidth().padding(start = 26.dp, end = 26.dp, top = 10.dp, bottom = 2.dp),
    ) {
        Spacer(Modifier.weight(PESO_COLUNA_DIA))
        Titulo("Máx\nMín °C", Modifier.weight(PESO_COLUNA_ICONE_E_TEMPERATURA))
        Titulo("Vento\n(rajada)", Modifier.weight(PESO_COLUNA_VENTO))
        Titulo("Chuva\nprob.", Modifier.weight(PESO_COLUNA_CHUVA))
        Titulo("Secar\nroupa", Modifier.weight(PESO_COLUNA_SECAGEM))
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
            .clip(RoundedCornerShape(18.dp)).background(corDeFundo).clickable(onClick = aoTocar)
            .padding(horizontal = 14.dp, vertical = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(nomeDoDia(dia.data, hoje), fontSize = 17.sp, fontWeight = FontWeight.Bold, color = CorTexto,
                modifier = Modifier.weight(PESO_COLUNA_DIA))
            // ícone do tempo com as temperaturas máxima e mínima por cima
            Box(Modifier.weight(PESO_COLUNA_ICONE_E_TEMPERATURA), contentAlignment = Alignment.Center) {
                Image(iconeDoTempo(dia.icone), contentDescription = dia.descricao,
                    modifier = Modifier.size(TAMANHO_ICONE_DO_DIA).alpha(0.55f))
                val sombraParaLer = Shadow(color = corDeFundo, offset = Offset.Zero, blurRadius = 8f)
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(formatarNumero(dia.temperaturaMaxima, "°"), fontSize = 19.sp,
                        fontWeight = FontWeight.Bold, color = CorTexto,
                        style = TextStyle(shadow = sombraParaLer))
                    Text(formatarNumero(dia.temperaturaMinima, "°"), fontSize = 14.sp,
                        fontWeight = FontWeight.Bold, color = CorTexto.copy(alpha = 0.75f),
                        style = TextStyle(shadow = sombraParaLer))
                }
            }
            Row(
                Modifier.weight(PESO_COLUNA_VENTO), horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.Bottom,
            ) {
                Text(formatarNumero(dia.ventoKmh), fontSize = 17.sp, fontWeight = FontWeight.Bold,
                    color = corDoVento(dia.ventoKmh))
                Text(" (${formatarNumero(dia.rajadaKmh)})", fontSize = 13.sp, color = corDoVento(dia.rajadaKmh))
            }
            Text(formatarNumero(dia.probabilidadeChuva, "%"), fontSize = 15.sp, color = CorAzul,
                textAlign = TextAlign.Center, modifier = Modifier.weight(PESO_COLUNA_CHUVA))
            val haHorasDeDiaPorVir = dia.analiseSecagem.horasDeDiaAnalisadas > 0
            Box(Modifier.weight(PESO_COLUNA_SECAGEM), contentAlignment = Alignment.Center) {
                PastilhaScore(if (haHorasDeDiaPorVir) dia.secagem?.score ?: 0.0 else null)
            }
        }
        AnimatedVisibility(visible = aberto) {
            Column(Modifier.padding(top = 8.dp)) {
                ResumoSecagem(dia, melhorDiaSecagem)
                if (dia.blocosQuatroHoras.isEmpty()) {
                    Text("Sem detalhe para este dia.", fontSize = 13.sp, color = CorTextoApagado)
                }
                if (dia.blocosQuatroHoras.isNotEmpty()) CabecalhoBlocos()
                dia.blocosQuatroHoras.forEach { bloco -> LinhaDoBloco(bloco) }
            }
        }
    }
}

/** Score de secagem numa pastilha: coral se é bom (>= 7), âmbar se dá (>= 5), neutro se não chega. */
@Composable
private fun PastilhaScore(score: Double?) {
    if (score == null) {
        Text("—", fontSize = 15.sp, color = CorTextoApagado)
        return
    }
    val pontos = Math.round(score)
    val (fundo, corTexto) = when {
        pontos >= 7 -> CorMarcaCoral to Color.White
        pontos >= SECAGEM_SCORE_MINIMO.toLong() -> CorMarcaAmbar to Color(0xFF3A2400)
        else -> CorTextoApagado.copy(alpha = 0.15f) to CorTextoApagado
    }
    Text("$pontos/10", fontSize = 13.sp, fontWeight = FontWeight.Bold, color = corTexto,
        modifier = Modifier.clip(RoundedCornerShape(50)).background(fundo)
            .padding(horizontal = 8.dp, vertical = 3.dp))
}

/** Explica, para o dia aberto, como correu a análise "estender roupa". */
@Composable
private fun ResumoSecagem(dia: DiaPrevisto, melhorDiaSecagem: Boolean) {
    val portugues = Locale("pt", "PT")
    val periodo = dia.secagem
    val analise = dia.analiseSecagem
    val linhas = mutableListOf<String>()
    when {
        analise.horasDeDiaAnalisadas == 0 -> linhas += "👕 As horas de dia deste dia já passaram."
        periodo == null -> linhas += "👕 Nenhuma hora de dia conta como seca."
        else -> {
            val score = "%.1f".format(portugues, periodo.score)
            linhas += "👕 Score $score/10: das ${periodo.horaInicio}h às ${periodo.horaFim}h (${periodo.horas} h seguidas), " +
                "a roupa consegue evaporar ${"%.1f".format(portugues, periodo.potencialMilimetros)} mm."
            linhas += "☀️ ${"%.1f".format(portugues, periodo.horasDeSolDireto)} h de sol direto · " +
                "💧 humidade mínima ${Math.round(periodo.humidadeMinima)} % · " +
                "💨 vento médio ${Math.round(periodo.ventoMedioKmh)} km/h"
            linhas += when {
                periodo.diaBom && melhorDiaSecagem -> "É o melhor dos 5 dias."
                periodo.diaBom -> "Dia bom, mas há outro melhor ou mais próximo."
                periodo.horas < SECAGEM_HORAS_MINIMAS -> "Não chega: são precisas $SECAGEM_HORAS_MINIMAS h seguidas."
                else -> "Não chega: é preciso score de ${SECAGEM_SCORE_MINIMO.toInt()} ou mais."
            }
        }
    }
    val motivos = listOfNotNull(
        analise.excluidasPorChuva.takeIf { it > 0 }?.let { "$it com chuva prevista" },
        analise.excluidasPorProbabilidade.takeIf { it > 0 }?.let { "$it com probabilidade de chuva acima de 20 %" },
        analise.excluidasPorHumidade.takeIf { it > 0 }?.let { "$it com humidade de ${SECAGEM_HUMIDADE_MAXIMA.toInt()} % ou mais" },
    )
    if (motivos.isNotEmpty()) linhas += "Horas de dia que não contaram: " + motivos.joinToString(", ") + "."
    Column(
        Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(10.dp))
            .background(CorFundo.copy(alpha = 0.5f)).padding(10.dp),
    ) {
        linhas.forEach { Text(it, fontSize = 13.sp, color = CorTexto) }
    }
}

/** Cabeçalho do detalhe de 4 em 4 horas (mesmas larguras que LinhaDoBloco). */
@Composable
private fun CabecalhoBlocos() {
    @Composable
    fun Titulo(texto: String, modifier: Modifier, alinhamento: TextAlign = TextAlign.Center) =
        Text(texto, fontSize = 11.sp, color = CorTextoApagado, fontWeight = FontWeight.Bold,
            textAlign = alinhamento, modifier = modifier)
    Row(Modifier.fillMaxWidth().padding(bottom = 2.dp)) {
        Titulo("Hora", Modifier.width(40.dp), TextAlign.Start)
        Spacer(Modifier.width(28.dp))
        Titulo("°C", Modifier.width(46.dp))
        Titulo("Vento (raj.)", Modifier.weight(1f))
        Titulo("Chuva", Modifier.width(48.dp))
        Titulo("mm", Modifier.width(56.dp), TextAlign.End)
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
            "${formatarNumero(bloco.ventoKmh)} (${formatarNumero(bloco.rajadaKmh)})",
            fontSize = 14.sp,
            color = if (bloco.jaPassou) CorTextoApagado else corDoVento(bloco.ventoKmh),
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
        "Puxa para atualizar · toca num dia para mais detalhe\n" +
            "Vento (rajada) em km/h · dados Open-Meteo",
        fontSize = 12.sp, color = CorTextoApagado, textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 16.dp),
    )
}
