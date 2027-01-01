package app.copycut.analysis

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.io.File
import java.nio.FloatBuffer

/** The looks model takes a square picture of this side, 3 channels, each value (v / 255 - 0.5) / 0.5. */
const val LOOKS_SIDE = 224

/** Numbers in one looks vector. */
const val LOOKS_DIM = 768

/**
 * How a frame looks, as the matcher compares it with a template's reference shots (ADR 0006):
 * SigLIP 2's image tower with half-precision weights, written by
 * `python -m copycut_analyzer.phone_looks export`, run on the phone with ONNX Runtime. The file
 * gives the same vectors as the desktop model (its `check` command). Nothing leaves the phone.
 */
class Looks(model: File) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private val session: OrtSession = OrtSession.SessionOptions().use {
        it.setIntraOpNumThreads(2)
        env.createSession(model.path, it)
    }

    /** The unit-length vector of one frame: [pixels] holds 3 x [LOOKS_SIDE] x [LOOKS_SIDE] values, channel by channel. */
    fun vector(pixels: FloatBuffer): FloatArray {
        require(pixels.remaining() == 3 * LOOKS_SIDE * LOOKS_SIDE) { "one frame of 3 x $LOOKS_SIDE x $LOOKS_SIDE values" }
        OnnxTensor.createTensor(env, pixels, longArrayOf(1, 3, LOOKS_SIDE.toLong(), LOOKS_SIDE.toLong())).use { input ->
            session.run(mapOf("pixel_values" to input)).use { result ->
                @Suppress("UNCHECKED_CAST")
                return (result[0].value as Array<FloatArray>)[0]
            }
        }
    }

    override fun close() = session.close()
}
