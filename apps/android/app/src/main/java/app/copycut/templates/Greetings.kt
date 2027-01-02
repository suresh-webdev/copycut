package app.copycut.templates

import android.content.Context
import app.copycut.analysis.LOOKS_DIM
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** Six greeting/graphic prompts followed by eight real-photo alternatives.
 * Compare against party, fireworks and sign photos so text alone is not a veto. */
internal class Greetings(context: Context) {
    private val prompts = context.assets.open("greetings.f32").use {
        ByteBuffer.wrap(it.readBytes()).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
    }
    fun graphic(vector: FloatArray): Boolean {
        if (vector.size != LOOKS_DIM) return false
        fun similarity(row: Int): Float {
            var sum = 0f
            for (i in vector.indices) sum += vector[i] * prompts[row * LOOKS_DIM + i]
            return sum
        }
        return (0..5).maxOf(::similarity) > (6..13).maxOf(::similarity) + 0.005f
    }
}
