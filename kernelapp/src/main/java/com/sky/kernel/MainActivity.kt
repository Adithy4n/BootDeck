package com.sky.kernel

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.view.WindowManager
import android.widget.*
import java.io.File
import kotlin.concurrent.thread

// Runs in the dualbooted ROM and flashes an AnyKernel3 zip to that ROM. All checks and writes are in skytool (kernel-inside).
class MainActivity : Activity() {
    private companion object { val work = Any() }

    private lateinit var state: TextView
    private lateinit var log: TextView
    private lateinit var flash: Button
    private lateinit var restart: Button

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        val pad = (20 * resources.displayMetrics.density).toInt()
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad) }
        state = TextView(this).apply { text = "Checking root\u2026"; textSize = 16f }
        flash = Button(this).apply { text = "Flash kernel zip"; isEnabled = false; setOnClickListener { pick() } }
        restart = Button(this).apply { text = "Restart"; isEnabled = false; setOnClickListener { askRestart() } }
        log = TextView(this).apply { typeface = Typeface.MONOSPACE; textSize = 12f; setTextIsSelectable(true) }
        for (v in listOf(state, flash, restart, log)) box.addView(v)
        setContentView(ScrollView(this).apply { fitsSystemWindows = true; addView(box) })
        check()
    }

    private fun check() = thread {
        val (code, out) = su("id -u; getprop ro.boot.sky_loader")
        val rooted = code == 0 && out.firstOrNull() == "0"
        val rom = out.getOrElse(1) { "" }
        runOnUiThread {
            state.text = when {
                !rooted -> "No root access. Grant it in your root manager, then open the app again."
                rom.isEmpty() -> "This is the main ROM. Open this app in the dualbooted ROM, or use BootDeck here."
                else -> "Running ROM: $rom\nOnly this ROM's kernel is changed."
            }
            flash.isEnabled = rooted && rom.isNotEmpty()
            restart.isEnabled = rooted
        }
    }

    private fun pick() = startActivityForResult(
        Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE), 1)

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        val uri = data?.data ?: return
        if (result != RESULT_OK) return
        AlertDialog.Builder(this).setTitle("Flash this kernel?")
            .setMessage("It must be an AnyKernel3 zip for this ROM. Only its anykernel.sh is read.\n\nThe old files are saved in Download. If the ROM does not start afterwards, pick the main ROM in the startup menu and flash it again with BootDeck.")
            .setNegativeButton("Cancel", null).setPositiveButton("Flash") { _, _ -> run(uri) }.show()
    }

    private fun run(uri: Uri) {
        flash.isEnabled = false
        restart.isEnabled = false
        log.text = ""
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        thread {
            val zip = File(filesDir, "kernel.zip")
            // a recreated activity has new buttons: a second flash must wait for the first
            val (code, out) = synchronized(work) {
                try {
                    (contentResolver.openInputStream(uri) ?: throw Exception("cannot open the file"))
                        .use { i -> zip.outputStream().use { i.copyTo(it) } }
                    su("'${applicationInfo.nativeLibraryDir}/libskytool.so' kernel-inside '${zip.path}'") { line ->
                        runOnUiThread { log.append(line + "\n") }
                    }
                } catch (e: Exception) { 1 to listOf("STOP: ${e.message}") } finally { zip.delete() }
            }
            runOnUiThread {
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                flash.isEnabled = true
                restart.isEnabled = true
                val text = if (code == 0) out.lastOrNull() else out.lastOrNull { it.startsWith("STOP") }
                if (!isFinishing && !isDestroyed) AlertDialog.Builder(this).setTitle(if (code == 0) "Done" else "Failed")
                    .setMessage(text ?: out.takeLast(5).joinToString("\n")).setPositiveButton("OK", null).show()
            }
        }
    }

    private fun askRestart() {
        AlertDialog.Builder(this).setTitle("Restart now?").setNegativeButton("Cancel", null)
            .setPositiveButton("Restart") { _, _ -> thread { su("svc power reboot") } }.show()
    }

    private fun su(command: String, line: (String) -> Unit = {}): Pair<Int, List<String>> = try {
        val p = ProcessBuilder("su", "-c", command).redirectErrorStream(true).start()
        val out = mutableListOf<String>()
        p.inputStream.bufferedReader().forEachLine { out.add(it); line(it) }
        p.waitFor() to out
    } catch (e: Exception) { 1 to listOf("STOP: ${e.message}") }
}
