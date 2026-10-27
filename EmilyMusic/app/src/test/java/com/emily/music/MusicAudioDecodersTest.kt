package com.emily.music

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class MusicAudioDecodersTest {
    @Test
    fun `software do Android vem antes do decoder do fabricante`() {
        // Ordem que o moto g22 devolve para audio/mpeg (rank do MediaTek na frente).
        val sistema = listOf("c2.mtk.mp3.decoder", "OMX.MTK.AUDIO.DECODER.MP3", "c2.android.mp3.decoder", "OMX.google.mp3.decoder")
        val ordem = MusicAudioDecoders.softwareFirst(sistema, MusicAudioDecoders::isPlatformSoftware)
        assertEquals(listOf("c2.android.mp3.decoder", "OMX.google.mp3.decoder", "c2.mtk.mp3.decoder", "OMX.MTK.AUDIO.DECODER.MP3"), ordem)
    }

    @Test
    fun `sem software disponivel a lista do sistema fica intacta`() {
        val sistema = listOf("c2.mtk.aac.decoder", "c2.qti.aac.decoder")
        assertEquals(sistema, MusicAudioDecoders.softwareFirst(sistema, MusicAudioDecoders::isPlatformSoftware))
        assertFalse(MusicAudioDecoders.isPlatformSoftware("c2.mtk.mp3.decoder"))
        assertTrue(MusicAudioDecoders.isPlatformSoftware("c2.android.aac.decoder"))
    }

    @Test
    fun `o player do servico usa os decoders escolhidos`() {
        val service = listOf("src/main/java/com/emily/music/EmilyMusicService.kt", "app/src/main/java/com/emily/music/EmilyMusicService.kt")
            .map(::File).first { it.exists() }.readText()
        assertTrue("ExoPlayer.Builder(this,MusicAudioDecoders.renderers(this))" in service)
    }

    @Test
    fun `decoder nunca e reaproveitado entre faixas nem no loop`() {
        val src = listOf("src/main/java/com/emily/music/MusicAudioDecoders.kt", "app/src/main/java/com/emily/music/MusicAudioDecoders.kt")
            .map(::File).first { it.exists() }.readText()
        assertTrue("DecoderReuseEvaluation.REUSE_RESULT_NO" in src)
        assertTrue("override fun shouldReleaseCodecInsteadOfFlushing() = true" in src)
    }
}
