package app.copycut.analysis

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.io.File
import java.nio.FloatBuffer
import java.nio.LongBuffer

/** The cut-out model takes a square picture of this side, 3 channels. */
const val CUTOUT_SIDE = 1024

/** Side of the mask it gives back: logits, over 0 is the subject. */
const val CUTOUT_MASK_SIDE = 256

// `phone_cutouts.py`: MEMORY_FRAMES, POINTER_FRAMES, PROMPT_SLOT (a unit test compares them)
const val CUTOUT_MEMORY_FRAMES = 6
const val CUTOUT_POINTER_FRAMES = 15
const val CUTOUT_PROMPT_SLOT = 6L

/** The earlier frames a tracked frame is given: whose memories, their rows in the model's time table, whose pointers. */
data class Earlier(val memories: List<Int>, val slots: List<Long>, val pointers: List<Int>)

/** `phone_cutouts.loop`'s bookkeeping for frame [t] (1 or later): the prompted frame, then the tracked frames before it. */
fun earlier(t: Int): Earlier {
    val back = (CUTOUT_MEMORY_FRAMES downTo 1).filter { t - it >= 1 }
    val near = (1..CUTOUT_POINTER_FRAMES).filter { t - it >= 1 }
    return Earlier(
        memories = listOf(0) + back.map { t - it },
        slots = listOf(CUTOUT_PROMPT_SLOT) + back.map { it - 1L },
        pointers = listOf(0) + near.map { t - it },
    )
}

/**
 * A subject followed through a clip's frames (ADR 0009): EdgeTAM as the three files written by
 * `python -m copycut_analyzer.phone_cutouts export`, run with ONNX Runtime. [follow] is that
 * module's `loop`, which its `check` command holds to the original model's mattes on the desktop.
 * Nothing leaves the phone.
 */
class Cutouts(dir: File) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private val enc = open(dir, "enc")
    private val first = open(dir, "first")
    private val track = open(dir, "track")

    private fun open(dir: File, name: String): OrtSession =
        env.createSession(File(dir, "$name.onnx").path, OrtSession.SessionOptions())

    /**
     * One mask per frame ([CUTOUT_MASK_SIDE] squared logits, row by row) of the subject inside [box] on
     * the first frame. Each frame holds 3 x [CUTOUT_SIDE] x [CUTOUT_SIDE] values, channel by channel;
     * [box] is x1, y1, x2, y2 in that square's pixels.
     */
    fun follow(frames: Sequence<FloatBuffer>, box: FloatArray): List<FloatArray> {
        require(box.size == 4) { "a box is x1, y1, x2, y2" }
        val masks = ArrayList<FloatArray>()
        val memories = ArrayList<FloatArray>()
        val pointers = ArrayList<FloatArray>()
        val side = CUTOUT_SIDE.toLong()
        for ((t, pixels) in frames.withIndex()) {
            require(pixels.remaining() == 3 * CUTOUT_SIDE * CUTOUT_SIDE) { "one frame of 3 x $CUTOUT_SIDE x $CUTOUT_SIDE values" }
            OnnxTensor.createTensor(env, pixels, longArrayOf(1, 3, side, side)).use { input ->
                enc.run(mapOf("pixels" to input)).use { seen ->
                    val features = listOf("f0", "f1", "f2").mapIndexed { i, name -> name to seen[i] as OnnxTensor }.toMap()
                    val out = if (t == 0) {
                        OnnxTensor.createTensor(env, FloatBuffer.wrap(box), longArrayOf(4)).use { first.run(features + ("box" to it)) }
                    } else {
                        val given = earlier(t)
                        stacked(given.memories.map { memories[it] }).use { memory ->
                            stacked(given.pointers.map { pointers[it] }).use { pointer ->
                                val slots = LongBuffer.wrap(given.slots.toLongArray())
                                OnnxTensor.createTensor(env, slots, longArrayOf(given.slots.size.toLong())).use {
                                    track.run(features + mapOf("memories" to memory, "slots" to it, "pointers" to pointer))
                                }
                            }
                        }
                    }
                    out.use {
                        masks += floats(it[0] as OnnxTensor)
                        pointers += floats(it[1] as OnnxTensor)
                        memories += floats(it[2] as OnnxTensor)
                    }
                }
            }
            // a tracked frame's memory is read by the six frames after it, then never again
            val spent = t - CUTOUT_MEMORY_FRAMES
            if (spent >= 1) memories[spent] = FloatArray(0)
        }
        return masks
    }

    /** The model's answer (a mask, as [follow] gives) to each of [boxes] on one frame: the picture is read once. */
    fun answers(pixels: FloatBuffer, boxes: List<FloatArray>): List<FloatArray> {
        val side = CUTOUT_SIDE.toLong()
        return OnnxTensor.createTensor(env, pixels, longArrayOf(1, 3, side, side)).use { input ->
            enc.run(mapOf("pixels" to input)).use { seen ->
                val features = listOf("f0", "f1", "f2").mapIndexed { i, name -> name to seen[i] as OnnxTensor }.toMap()
                boxes.map { box ->
                    OnnxTensor.createTensor(env, FloatBuffer.wrap(box), longArrayOf(4)).use { b ->
                        first.run(features + ("box" to b)).use { floats(it[0] as OnnxTensor) }
                    }
                }
            }
        }
    }

    private fun floats(tensor: OnnxTensor): FloatArray = tensor.floatBuffer.let { b -> FloatArray(b.remaining()).also(b::get) }

    /** Rows of equal length as one tensor: (rows, 512, 64) for memories, (rows, 256) for pointers. */
    private fun stacked(rows: List<FloatArray>): OnnxTensor {
        val length = rows[0].size
        val all = FloatBuffer.allocate(rows.size * length)
        rows.forEach(all::put)
        all.rewind()
        val shape = if (length == 256) longArrayOf(rows.size.toLong(), 256) else longArrayOf(rows.size.toLong(), 512, 64)
        return OnnxTensor.createTensor(env, all, shape)
    }

    override fun close() {
        enc.close()
        first.close()
        track.close()
    }
}
