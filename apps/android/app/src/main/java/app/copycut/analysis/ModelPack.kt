package app.copycut.analysis

import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.util.zip.ZipInputStream

// Pin the four weights shipped with 50109e0. Never pass an unverified import to ONNX.
internal object ModelPack {
    private val expected = mapOf(
        "looks.onnx" to "0f055e8ba61f6ffc566ff77bf7225e555116e003b07544a3c346405528bf6a57",
        "cutouts/enc.onnx" to "000650ff232e0fcf54f79fd94bfe468d78a6f9918b728fa9c75d0d5a15d73480",
        "cutouts/first.onnx" to "65d39692f932de5cce3e344b18365dad895607024d95a5d8f4eb44ac74ece157",
        "cutouts/track.onnx" to "507f6bfff1f75e7723ba9fb231fa7b6b7cbdff7b856ffff9267921ac14bad55e",
    )

    fun complete(dir: File) = expected.keys.all { File(dir, it).isFile }

    fun install(input: InputStream, dir: File) {
        dir.mkdirs()
        val staging = kotlin.io.path.createTempDirectory(dir.toPath(), "import").toFile()
        try {
            val remaining = expected.keys.toMutableSet()
            val buffer = ByteArray(128 * 1024)
            var budget = 512L * 1024 * 1024
            ZipInputStream(input.buffered()).use { zip ->
                while (remaining.isNotEmpty()) {
                    val entry = requireNotNull(zip.nextEntry)
                    val name = entry.name.removePrefix("assets/models/")
                    val wanted = remaining.remove(name)
                    val digest = MessageDigest.getInstance("SHA-256")
                    val target = if (wanted) File(staging, name).apply { parentFile!!.mkdirs() } else null
                    target?.outputStream().use { out ->
                        while (true) {
                            val n = zip.read(buffer)
                            if (n < 0) break
                            budget -= n
                            require(budget >= 0)
                            if (out != null) {
                                digest.update(buffer, 0, n)
                                out.write(buffer, 0, n)
                            }
                        }
                    }
                    if (wanted) require(digest.digest().joinToString("") { "%02x".format(it) } == expected[name])
                }
            }
            for (name in expected.keys) {
                val dest = File(dir, name)
                dest.parentFile!!.mkdirs()
                check(File(staging, name).renameTo(dest))
            }
        } finally {
            staging.deleteRecursively()
        }
    }
}
