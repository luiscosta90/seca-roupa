package pt.luiscosta.tempo

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** Detalhe de um bloco de 4 horas (00h, 04h, 08h, 12h, 16h, 20h). */
data class BlocoQuatroHoras(
    val horaInicio: Int,
    val icone: String,
    val descricao: String,
    val temperatura: Double?,
    val ventoNos: Double?,
    val rajadaNos: Double?,
    val probabilidadeChuva: Double?,
    val chuvaMilimetros: Double,
    val jaPassou: Boolean,
)

/** Melhor período contínuo de horas secas de um dia (para estender roupa). */
data class PeriodoSecagem(
    val horaInicio: Int,
    val horaFim: Int,
    val horas: Int,
    val potencialMilimetros: Double,
    val horasDeSolDireto: Double,
    val humidadeMinima: Double,
    val somaDoVentoNos: Double,
) {
    /** 0 a 10: milímetros evaporáveis face a um dia de verão excelente (3 mm). */
    val score: Double
        get() = minOf(10.0, 10.0 * potencialMilimetros / SECAGEM_MILIMETROS_DE_REFERENCIA)

    val ventoMedioNos: Double
        get() = somaDoVentoNos / horas

    val diaBom: Boolean
        get() = horas >= SECAGEM_HORAS_MINIMAS && score >= SECAGEM_SCORE_MINIMO
}

/** Porque é que as horas de dia (ainda por vir) não contaram como "secas". */
data class AnaliseSecagemDoDia(
    val horasDeDiaAnalisadas: Int = 0,
    val excluidasPorChuva: Int = 0,
    val excluidasPorProbabilidade: Int = 0,
    val excluidasPorHumidade: Int = 0,
)

data class DiaPrevisto(
    val data: LocalDate,
    val icone: String,
    val descricao: String,
    val temperaturaMinima: Double?,
    val temperaturaMaxima: Double?,
    val probabilidadeChuva: Double?,
    val ventoNos: Double?,
    val rajadaNos: Double?,
    val blocosQuatroHoras: List<BlocoQuatroHoras>,
    val secagem: PeriodoSecagem?,
    val analiseSecagem: AnaliseSecagemDoDia,
)

data class Previsao(
    val temperaturaAgora: Double?,
    val iconeAgora: String,
    val descricaoAgora: String,
    val dias: List<DiaPrevisto>,
    val indiceMelhorDiaSecagem: Int?,
    val obtidaEm: LocalDateTime,
)

// Regras do "melhor dia para secar roupa":
// hora seca = de dia, chuva < 0,1 mm, probabilidade <= 20 %, humidade < 85 %;
// potencial = soma da evaporação de uma superfície molhada (Penman, água livre) nessas horas,
// com o sol direto a contar o dobro do difuso.
const val SECAGEM_PROB_CHUVA_MAXIMA = 20.0
const val SECAGEM_CHUVA_MAXIMA_MM = 0.1
const val SECAGEM_HUMIDADE_MAXIMA = 85.0
const val SECAGEM_HORAS_MINIMAS = 4
const val SECAGEM_MILIMETROS_DE_REFERENCIA = 3.0
const val SECAGEM_SCORE_MINIMO = 5.0
const val SECAGEM_VANTAGEM_DIA_DISTANTE_PONTOS = 1.0

/**
 * Evaporação de uma superfície molhada numa hora, em mm (equação de Penman para água livre,
 * na forma de Shuttleworth). O sol direto conta o dobro do difuso; 70 % da radiação fica
 * como radiação líquida (desconta o reflexo e a perda de calor por infravermelhos).
 */
fun evaporacaoPenmanNumaHora(
    temperaturaGraus: Double,
    humidadeRelativa: Double,
    ventoNos: Double,
    radiacaoDiretaWattsPorMetro: Double,
    radiacaoDifusaWattsPorMetro: Double,
): Double {
    val calorLatenteVaporizacao = 2.45 // MJ/kg
    val constantePsicrometrica = 0.066 // kPa/°C, perto do nível do mar
    val pressaoSaturacao = 0.6108 * Math.exp(17.27 * temperaturaGraus / (temperaturaGraus + 237.3)) // kPa
    val pressaoVapor = pressaoSaturacao * humidadeRelativa / 100.0
    val declivePressaoSaturacao = 4098.0 * pressaoSaturacao / Math.pow(temperaturaGraus + 237.3, 2.0)
    val ventoDoisMetrosMetrosPorSegundo = ventoNos * 0.5144 * 0.748 // de 10 m para 2 m de altura
    val radiacaoEfetivaWattsPorMetro =
        0.7 * (radiacaoDiretaWattsPorMetro + 0.5 * radiacaoDifusaWattsPorMetro)
    val radiacaoMegajoulesPorHora = radiacaoEfetivaWattsPorMetro * 3600.0 / 1_000_000.0
    val parcelaDoSol = declivePressaoSaturacao / (declivePressaoSaturacao + constantePsicrometrica) *
        radiacaoMegajoulesPorHora / calorLatenteVaporizacao
    val parcelaDoArSecoEVento = constantePsicrometrica / (declivePressaoSaturacao + constantePsicrometrica) *
        6.43 * (1 + 0.536 * ventoDoisMetrosMetrosPorSegundo) *
        maxOf(0.0, pressaoSaturacao - pressaoVapor) / calorLatenteVaporizacao / 24.0
    return maxOf(0.0, parcelaDoSol + parcelaDoArSecoEVento)
}

private val horasInicioBlocos = setOf(0, 4, 8, 12, 16, 20)
private val iconeDeNoite = mapOf("sol" to "lua", "parcial" to "lua_parcial", "aguaceiros" to "chuva")

/** Códigos WMO usados pela Open-Meteo: descrição e ícone. */
fun descricaoEIcone(codigoTempo: Int?): Pair<String, String> = when (codigoTempo) {
    0 -> "Céu limpo" to "sol"
    1 -> "Pouco nublado" to "parcial"
    2 -> "Parcialmente nublado" to "parcial"
    3 -> "Nublado" to "nublado"
    45, 48 -> "Nevoeiro" to "nevoeiro"
    51 -> "Chuvisco fraco" to "chuva"
    53 -> "Chuvisco" to "chuva"
    55 -> "Chuvisco forte" to "chuva"
    56, 57 -> "Chuvisco gelado" to "chuva"
    61 -> "Chuva fraca" to "chuva"
    63 -> "Chuva" to "chuva"
    65 -> "Chuva forte" to "chuva"
    66, 67 -> "Chuva gelada" to "chuva"
    71 -> "Neve fraca" to "neve"
    73 -> "Neve" to "neve"
    75 -> "Neve forte" to "neve"
    77 -> "Grãos de neve" to "neve"
    80 -> "Aguaceiros fracos" to "aguaceiros"
    81 -> "Aguaceiros" to "aguaceiros"
    82 -> "Aguaceiros fortes" to "aguaceiros"
    85, 86 -> "Aguaceiros de neve" to "neve"
    95 -> "Trovoada" to "trovoada"
    96, 99 -> "Trovoada com granizo" to "trovoada"
    else -> "—" to "nublado"
}

private fun JSONArray?.numeroNaPosicao(posicao: Int): Double? =
    if (this == null || posicao >= length() || isNull(posicao)) null else getDouble(posicao)

private fun JSONArray?.inteiroNaPosicao(posicao: Int): Int? = numeroNaPosicao(posicao)?.toInt()

/** Pede a previsão de 5 dias à Open-Meteo (gratuita, sem chave) e prepara-a para o ecrã. */
suspend fun obterPrevisao(local: Local): Previsao = withContext(Dispatchers.IO) {
    val variaveisDiarias = listOf(
        "weather_code", "temperature_2m_max", "temperature_2m_min",
        "precipitation_probability_max", "wind_speed_10m_max", "wind_gusts_10m_max",
    ).joinToString(",")
    val variaveisHorarias = listOf(
        "weather_code", "temperature_2m", "precipitation_probability", "precipitation",
        "wind_speed_10m", "wind_gusts_10m", "is_day", "relative_humidity_2m",
        "direct_radiation", "diffuse_radiation", "sunshine_duration",
    ).joinToString(",")
    val endereco = "https://api.open-meteo.com/v1/forecast" +
        "?latitude=${local.latitude}&longitude=${local.longitude}" +
        "&daily=$variaveisDiarias&hourly=$variaveisHorarias" +
        "&current=temperature_2m,weather_code,is_day" +
        "&timezone=auto&forecast_days=5&wind_speed_unit=kn"
    interpretarPrevisao(JSONObject(pedirTexto(endereco)))
}

fun interpretarPrevisao(resposta: JSONObject): Previsao {
    val fusoHorario = ZoneId.of(resposta.optString("timezone", "Europe/Lisbon"))
    val agora = LocalDateTime.now(fusoHorario)
    val inicioDaHoraAtual = agora.withMinute(0).withSecond(0).withNano(0)

    // --- dados horários: blocos de 4 h e análise de secagem
    val horario = resposta.getJSONObject("hourly")
    val instantes = horario.getJSONArray("time")
    val blocosPorData = mutableMapOf<LocalDate, MutableList<BlocoQuatroHoras>>()
    val melhorSecagemPorData = mutableMapOf<LocalDate, PeriodoSecagem>()
    val periodoAtualPorData = mutableMapOf<LocalDate, PeriodoSecagem?>()
    val analisePorData = mutableMapOf<LocalDate, AnaliseSecagemDoDia>()

    for (posicao in 0 until instantes.length()) {
        val instante = LocalDateTime.parse(instantes.getString(posicao))
        val data = instante.toLocalDate()
        val hora = instante.hour
        val eDeDia = horario.optJSONArray("is_day").inteiroNaPosicao(posicao) == 1

        if (hora in horasInicioBlocos) {
            val posicoesDoBloco = posicao until minOf(posicao + 4, instantes.length())
            fun maximoNoBloco(variavel: String) =
                posicoesDoBloco.mapNotNull { horario.optJSONArray(variavel).numeroNaPosicao(it) }.maxOrNull()
            val chuvaDoBloco = posicoesDoBloco.sumOf {
                horario.optJSONArray("precipitation").numeroNaPosicao(it) ?: 0.0
            }
            var (descricao, icone) = descricaoEIcone(horario.optJSONArray("weather_code").inteiroNaPosicao(posicao))
            if (!eDeDia) icone = iconeDeNoite[icone] ?: icone
            blocosPorData.getOrPut(data) { mutableListOf() }.add(
                BlocoQuatroHoras(
                    horaInicio = hora,
                    icone = icone,
                    descricao = descricao,
                    temperatura = horario.optJSONArray("temperature_2m").numeroNaPosicao(posicao),
                    ventoNos = maximoNoBloco("wind_speed_10m"),
                    rajadaNos = maximoNoBloco("wind_gusts_10m"),
                    probabilidadeChuva = maximoNoBloco("precipitation_probability"),
                    chuvaMilimetros = Math.round(chuvaDoBloco * 10) / 10.0,
                    jaPassou = instante.plusHours(4) <= agora,
                )
            )
        }

        val chuvaMilimetros = horario.optJSONArray("precipitation").numeroNaPosicao(posicao) ?: 0.0
        val probabilidadeChuva = horario.optJSONArray("precipitation_probability").numeroNaPosicao(posicao) ?: 0.0
        val humidade = horario.optJSONArray("relative_humidity_2m").numeroNaPosicao(posicao)
        val horaSeca = eDeDia && !instante.isBefore(inicioDaHoraAtual) &&
            chuvaMilimetros < SECAGEM_CHUVA_MAXIMA_MM &&
            probabilidadeChuva <= SECAGEM_PROB_CHUVA_MAXIMA &&
            humidade != null && humidade < SECAGEM_HUMIDADE_MAXIMA
        if (eDeDia && !instante.isBefore(inicioDaHoraAtual)) {
            val analise = analisePorData[data] ?: AnaliseSecagemDoDia()
            analisePorData[data] = when {
                chuvaMilimetros >= SECAGEM_CHUVA_MAXIMA_MM ->
                    analise.copy(excluidasPorChuva = analise.excluidasPorChuva + 1)
                probabilidadeChuva > SECAGEM_PROB_CHUVA_MAXIMA ->
                    analise.copy(excluidasPorProbabilidade = analise.excluidasPorProbabilidade + 1)
                humidade == null || humidade >= SECAGEM_HUMIDADE_MAXIMA ->
                    analise.copy(excluidasPorHumidade = analise.excluidasPorHumidade + 1)
                else -> analise
            }.let { it.copy(horasDeDiaAnalisadas = it.horasDeDiaAnalisadas + 1) }
        }
        if (!horaSeca) {
            periodoAtualPorData[data] = null
            continue
        }
        val humidadeDaHora = humidade ?: continue
        val ventoNos = horario.optJSONArray("wind_speed_10m").numeroNaPosicao(posicao) ?: 0.0
        val evaporacao = evaporacaoPenmanNumaHora(
            temperaturaGraus = horario.optJSONArray("temperature_2m").numeroNaPosicao(posicao) ?: 15.0,
            humidadeRelativa = humidadeDaHora,
            ventoNos = ventoNos,
            radiacaoDiretaWattsPorMetro = horario.optJSONArray("direct_radiation").numeroNaPosicao(posicao) ?: 0.0,
            radiacaoDifusaWattsPorMetro = horario.optJSONArray("diffuse_radiation").numeroNaPosicao(posicao) ?: 0.0,
        )
        val horasDeSol = (horario.optJSONArray("sunshine_duration").numeroNaPosicao(posicao) ?: 0.0) / 3600.0
        val periodoAnterior = periodoAtualPorData[data]
        val periodo = if (periodoAnterior == null) {
            PeriodoSecagem(hora, hora + 1, 1, evaporacao, horasDeSol, humidadeDaHora, ventoNos)
        } else {
            periodoAnterior.copy(
                horaFim = hora + 1,
                horas = periodoAnterior.horas + 1,
                potencialMilimetros = periodoAnterior.potencialMilimetros + evaporacao,
                horasDeSolDireto = periodoAnterior.horasDeSolDireto + horasDeSol,
                humidadeMinima = minOf(periodoAnterior.humidadeMinima, humidadeDaHora),
                somaDoVentoNos = periodoAnterior.somaDoVentoNos + ventoNos,
            )
        }
        periodoAtualPorData[data] = periodo
        val melhorAteAgora = melhorSecagemPorData[data]
        if (melhorAteAgora == null || periodo.potencialMilimetros > melhorAteAgora.potencialMilimetros) {
            melhorSecagemPorData[data] = periodo
        }
    }

    // --- dados diários
    val diario = resposta.getJSONObject("daily")
    val datas = diario.getJSONArray("time")
    val dias = (0 until datas.length()).map { posicao ->
        val data = LocalDate.parse(datas.getString(posicao))
        val (descricao, icone) = descricaoEIcone(diario.optJSONArray("weather_code").inteiroNaPosicao(posicao))
        DiaPrevisto(
            data = data,
            icone = icone,
            descricao = descricao,
            temperaturaMinima = diario.optJSONArray("temperature_2m_min").numeroNaPosicao(posicao),
            temperaturaMaxima = diario.optJSONArray("temperature_2m_max").numeroNaPosicao(posicao),
            probabilidadeChuva = diario.optJSONArray("precipitation_probability_max").numeroNaPosicao(posicao),
            ventoNos = diario.optJSONArray("wind_speed_10m_max").numeroNaPosicao(posicao),
            rajadaNos = diario.optJSONArray("wind_gusts_10m_max").numeroNaPosicao(posicao),
            blocosQuatroHoras = blocosPorData[data].orEmpty(),
            secagem = melhorSecagemPorData[data],
            analiseSecagem = analisePorData[data] ?: AnaliseSecagemDoDia(),
        )
    }

    // --- agora
    val atual = resposta.optJSONObject("current")
    var (descricaoAgora, iconeAgora) = descricaoEIcone(atual?.optInt("weather_code", -1))
    if (atual?.optInt("is_day", 1) == 0) iconeAgora = iconeDeNoite[iconeAgora] ?: iconeAgora

    return Previsao(
        temperaturaAgora = atual?.let { if (it.isNull("temperature_2m")) null else it.getDouble("temperature_2m") },
        iconeAgora = iconeAgora,
        descricaoAgora = descricaoAgora,
        dias = dias,
        indiceMelhorDiaSecagem = indiceMelhorDiaSecagem(dias),
        obtidaEm = agora,
    )
}

/** O dia bom (score >= 5) mais próximo ganha, a não ser que um mais distante tenha pelo menos 1 ponto a mais. */
fun indiceMelhorDiaSecagem(dias: List<DiaPrevisto>): Int? {
    var indiceMelhor: Int? = null
    dias.forEachIndexed { indiceDia, dia ->
        val periodo = dia.secagem ?: return@forEachIndexed
        if (!periodo.diaBom) return@forEachIndexed
        val atual = indiceMelhor
        if (atual == null ||
            periodo.score >= dias[atual].secagem!!.score + SECAGEM_VANTAGEM_DIA_DISTANTE_PONTOS
        ) {
            indiceMelhor = indiceDia
        }
    }
    return indiceMelhor
}
