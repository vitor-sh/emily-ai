package com.emily.music

import android.content.Context
import android.os.Handler
import androidx.media3.common.Format
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DecoderReuseEvaluation
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.audio.AudioRendererEventListener
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.MediaCodecAudioRenderer
import androidx.media3.exoplayer.mediacodec.MediaCodecAdapter
import androidx.media3.exoplayer.mediacodec.MediaCodecInfo
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector

/**
 * Decodificador de áudio novo a cada faixa e a cada volta do loop.
 *
 * Por padrão o ExoPlayer reaproveita o MESMO decodificador para todas as faixas do mesmo formato e
 * só o "limpa" (flush) quando a faixa repete. Em 15/10 o loop de "I Loved You (Short Ver.)" deixou
 * o decodificador AAC (c2.android.aac.decoder) soltando som de um lado só; como ele era reaproveitado,
 * todas as músicas seguintes saíam iguais até forçar a parada do app (o log mostrou um único
 * decodificador criado para a sessão inteira, e a saída do sistema continuava estéreo, com os dois
 * lados no mesmo volume). Recriar custa dezenas de milissegundos numa troca de faixa e impede que um
 * defeito de uma faixa passe para as outras, venha do decodificador que vier.
 *
 * Também prefere o decodificador de software do Android ao do fabricante (MediaTek no moto g22):
 * é o mesmo em qualquer celular. O do fabricante continua como reserva (fallback).
 */
@UnstableApi
internal object MusicAudioDecoders {
    val selector = MediaCodecSelector { mime, secure, tunneling ->
        val all = MediaCodecSelector.DEFAULT.getDecoderInfos(mime, secure, tunneling)
        if (mime.startsWith("audio/")) softwareFirst(all) { it.softwareOnly || isPlatformSoftware(it.name) } else all
    }

    fun renderers(context: Context): DefaultRenderersFactory = object : DefaultRenderersFactory(context) {
        override fun buildAudioRenderers(
            context: Context, extensionRendererMode: Int, mediaCodecSelector: MediaCodecSelector,
            enableDecoderFallback: Boolean, audioSink: AudioSink, eventHandler: Handler,
            eventListener: AudioRendererEventListener, out: ArrayList<Renderer>,
        ) {
            // Sem extensões de áudio no app: o único renderer de áudio é este.
            out.add(FreshCodecAudioRenderer(context, codecAdapterFactory, mediaCodecSelector,
                enableDecoderFallback, eventHandler, eventListener, audioSink))
        }
    }.setMediaCodecSelector(selector).setEnableDecoderFallback(true)

    internal fun isPlatformSoftware(name: String) =
        name.startsWith("c2.android.") || name.startsWith("OMX.google.")

    /** Ordem estável: software primeiro, mantendo a ordem do sistema dentro de cada grupo. */
    internal fun <T> softwareFirst(codecs: List<T>, software: (T) -> Boolean): List<T> =
        codecs.filter(software) + codecs.filterNot(software)

    /** Nunca reaproveita nem só limpa o decodificador: troca de faixa, loop e seek criam um novo. */
    private class FreshCodecAudioRenderer(
        context: Context, adapter: MediaCodecAdapter.Factory, selector: MediaCodecSelector, fallback: Boolean,
        handler: Handler, listener: AudioRendererEventListener, sink: AudioSink,
    ) : MediaCodecAudioRenderer(context, adapter, selector, fallback, handler, listener, sink) {
        override fun canReuseCodec(info: MediaCodecInfo, oldFormat: Format, newFormat: Format) =
            DecoderReuseEvaluation(info.name, oldFormat, newFormat,
                DecoderReuseEvaluation.REUSE_RESULT_NO, DecoderReuseEvaluation.DISCARD_REASON_APP_OVERRIDE)

        override fun shouldReleaseCodecInsteadOfFlushing() = true
    }
}
