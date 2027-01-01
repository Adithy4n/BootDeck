package com.sky.sandbox

import android.app.Activity
import android.content.DialogInterface
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.net.Uri
import android.os.Bundle
import android.provider.DocumentsContract
import android.system.Os
import android.text.Editable
import android.text.TextWatcher
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.*
import androidx.core.content.FileProvider
import androidx.drawerlayout.widget.DrawerLayout
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private companion object { val rootWork = Any() }

    private lateinit var log: TextView
    private lateinit var progress: LinearProgressIndicator
    private lateinit var loaderState: TextView
    private lateinit var romState: TextView
    private lateinit var romName: TextView
    private lateinit var rootState: TextView
    private lateinit var jobCard: LinearLayout
    private lateinit var jobTitle: TextView
    private lateinit var percent: TextView
    private val buttons = mutableListOf<View>()

    // a dualbooted ROM: its entry in boot.cfg, and the name people see
    private class Rom(val id: String, val title: String, val incomplete: Boolean = false) {
        val shown get() = if (incomplete) "$title (incomplete)" else title
    }
    private val firstRom = Rom("rom", "Dualbooted ROM")
    private var current = firstRom
    private val prefs by lazy { getSharedPreferences("roms", MODE_PRIVATE) }

    private val romZip = 1
    private val kernelZip = 3
    private val logFile = 4
    private val initFile = 5
    private val bootLogFile = 6
    private val magiskZip = 7
    private lateinit var chooseRow: View
    // off: one dualbooted ROM, and nothing asks which. On: every action asks first
    private var multi: Boolean
        get() = prefs.getBoolean("multi", false)
        set(on) { prefs.edit().putBoolean("multi", on).apply(); showMulti() }
    private lateinit var drawer: DrawerLayout

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val box = column().apply { setPadding(dp(20), dp(16), dp(20), dp(32)) }

        val top = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        top.addView(label("BootDeck", 24f, R.color.on_bg, true), LinearLayout.LayoutParams(0, -2, 1f))
        top.addView(ImageView(this).apply {
            setImageResource(R.drawable.ic_menu)
            imageTintList = ColorStateList.valueOf(getColor(R.color.on_bg))
            contentDescription = "Menu"
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = tappable(R.color.bg, 24)
            setOnClickListener { drawer.openDrawer(Gravity.END) }
        }, LinearLayout.LayoutParams(dp(48), dp(48)))
        box.addView(top)
        rootState = label("Checking root\u2026", 13f, R.color.muted)
        box.addView(rootState, gap(20))

        box.addView(label("Status", 14f, R.color.muted, true), gap(8))
        // status: the loader, and under it the Dualbooted ROM it can start
        val map = column().apply { background = shape(R.color.surface, 24); setPadding(dp(8), dp(8), dp(8), dp(8)) }
        val loader = row(R.drawable.ic_loader, "Boot loader", "Tap to check", R.color.on_bg, R.color.surface) {
            status("status-loader", "Loader", loaderState)
        }
        loaderState = loader.second
        map.addView(loader.first)
        map.addView(View(this).apply { setBackgroundColor(getColor(R.color.outline)) },
            LinearLayout.LayoutParams(-1, dp(1)).apply { setMargins(dp(12), dp(4), dp(12), dp(8)) })
        val rom = row(R.drawable.ic_rom, "Dualbooted ROM", "Tap to check", R.color.primary, R.color.tonal) {
            if (multi) withRom("Check which ROM?") { status("status-rom", "ROM", romState) } else status("status-rom", "ROM", romState)
        }
        romState = rom.second
        map.addView(rom.first)
        val choose = row(R.drawable.ic_menu, "Choose ROM", "", R.color.on_bg, R.color.surface) { chooseRom() }
        romName = choose.second
        map.addView(choose.first)
        chooseRow = choose.first
        select(Rom(prefs.getString("id", null) ?: firstRom.id, prefs.getString("title", null) ?: firstRom.title))
        box.addView(map, gap(16))

        // shown only once a job has started
        jobCard = column().apply {
            background = shape(R.color.surface, 24)
            setPadding(dp(20), dp(16), dp(20), dp(16))
            visibility = View.GONE
        }
        val head = LinearLayout(this)
        jobTitle = label("", 16f, R.color.on_bg, true)
        percent = label("", 16f, R.color.primary, true)
        head.addView(jobTitle, LinearLayout.LayoutParams(0, -2, 1f))
        head.addView(percent)
        jobCard.addView(head, gap(10))
        progress = LinearProgressIndicator(this).apply {
            max = 100; visibility = View.GONE
            trackThickness = dp(8); trackCornerRadius = dp(4)
        }
        jobCard.addView(progress, gap(10))
        log = label("", 12f, R.color.muted).apply { typeface = Typeface.MONOSPACE; setTextIsSelectable(true) }
        jobCard.addView(log)
        box.addView(jobCard, gap(16))

        box.addView(label("Dualbooted ROM", 14f, R.color.muted, true), gap(8))
        val flash = row(R.drawable.ic_flash, "Flash ROM", "Install from a full OTA zip", R.color.on_primary, R.color.primary) {
            if (multi) romToInstall { pickFile(romZip) } else pickFile(romZip)
        }
        box.addView(flash.first, gap(8))
        box.addView(row(R.drawable.ic_rom, "Boot once", "Restart into a ROM one time, without the menu",
            R.color.on_bg, R.color.surface) { withRom("Boot which ROM once?") { confirmOnce() } }.first, gap(8))
        val kernel = row(R.drawable.ic_kernel, "Flash kernel", "Put a kernel zip on the Dualbooted ROM", R.color.on_bg, R.color.surface) {
            withRom("Flash the kernel of which ROM?") { pickFile(kernelZip) }
        }
        box.addView(kernel.first, gap(28))

        box.addView(label("Reset a ROM", 14f, R.color.muted, true), gap(8))
        box.addView(row(R.drawable.ic_erase, "Format ROM data", "Wipes apps and files, keeps the ROM",
            R.color.on_bg, R.color.surface) { withRom("Format which ROM?") { confirmFormat() } }.first, gap(8))
        box.addView(row(R.drawable.ic_erase, "Erase ROM", "Removes one ROM completely",
            R.color.danger, R.color.surface) { withRom("Erase which ROM?") { confirmErase() } }.first)

        drawer = DrawerLayout(this)
        drawer.addView(ScrollView(this).apply { fitsSystemWindows = true; addView(box) }, DrawerLayout.LayoutParams(-1, -1))
        drawer.addView(menu(), DrawerLayout.LayoutParams(dp(304), -1, Gravity.END))
        setContentView(drawer)
        showMulti()
        checkRoot()
    }

    private fun select(rom: Rom) {
        current = rom
        prefs.edit().putString("id", rom.id).putString("title", rom.title).apply()
        romName.text = "${rom.title}  \u2022  used by every action below"
        romState.text = "Tap to check"
        romState.setTextColor(getColor(R.color.muted))
    }

    // status.sh roms: "NAME TITLE", or "? NAME" for images whose boot files are missing
    private fun listRoms(then: (List<Rom>) -> Unit) = busy {
        val (code, lines) = try { unpack(); sh("status-roms", "-") } catch (e: Exception) { 1 to listOf("STOP: ${e.message}") }
        val roms = lines.map { it.split(" ") }.filter { it.size == 2 }.map { (a, b) ->
            if (a == "?") Rom(b, if (b == firstRom.id) firstRom.title else b.take(24), true)
            else Rom(a, if (b == "rom") firstRom.title else b.replace('_', ' '))
        }
        runOnUiThread {
            if (code == 0) then(roms) else show("Cannot list the ROMs", lines.joinToString("\n"))
        }
    }

    private fun showMulti() { chooseRow.visibility = if (multi) View.VISIBLE else View.GONE }

    private fun askMulti() {
        if (!multi) return ask("Turn on several ROMs?", "Turn on", "You can then install up to 7 ROMs, each with its own data. Every action asks which ROM it is for. Each ROM needs about 8 GiB plus its own size.") { multi = true }
        // one that is hidden could still be started, but not be seen or erased here
        listRoms { roms ->
            if (roms.size > 1) show("Erase the others first", "${roms.size} ROMs are installed. Erase all but one, then turn this off.")
            else { select(roms.firstOrNull() ?: firstRom); multi = false; show("Several ROMs is off", "The app works on one Dualbooted ROM.") }
        }
    }

    // a ROM to write over, or a new one
    private fun romToInstall(then: () -> Unit) = listRoms { roms ->
        val dialog = MaterialAlertDialogBuilder(this).setTitle("Install as which ROM?").setNegativeButton("Cancel", null)
            .setPositiveButton("New ROM") { _, _ ->
                if (roms.size >= 7) show("No room", "The boot loader takes 7 ROMs besides the main one. Erase one first.") else addRom(roms, then)
            }
        if (roms.isEmpty()) dialog.setMessage("No dualbooted ROM is installed yet.")
        else dialog.setItems(numbered(roms)) { _, i -> select(roms[i]); then() }
        dialog.show()
    }

    // asks which ROM if there are several, makes it the current one, then goes on
    private fun withRom(question: String, then: () -> Unit) = listRoms { roms ->
        when (roms.size) {
            0 -> show("No ROM", "No dualbooted ROM is installed.")
            1 -> { select(roms[0]); then() }
            else -> MaterialAlertDialogBuilder(this).setTitle(question)
                .setItems(numbered(roms)) { _, i -> select(roms[i]); then() }
                .setNegativeButton("Cancel", null).show()
        }
    }

    // the main ROM is 1 in the loader menu, so these start at 2 there too
    private fun numbered(roms: List<Rom>) = roms.mapIndexed { i, r -> if (r.incomplete) r.shown else "${i + 2}. ${r.shown}" }.toTypedArray()

    private fun chooseRom() = listRoms { roms ->
        val dialog = MaterialAlertDialogBuilder(this).setTitle("Choose ROM")
            .setNegativeButton("Cancel", null)
            // the loader takes 8 entries, one is the main ROM
            .setPositiveButton("Add another") { _, _ ->
                if (roms.size >= 7) show("No room", "The boot loader takes 7 ROMs besides the main one. Erase one first.") else addRom(roms)
            }
        if (roms.any { it.id == current.id && !it.incomplete })
            dialog.setNeutralButton("Rename ${current.title}") { _, _ -> renameRom() }
        if (roms.isEmpty()) dialog.setMessage("No dualbooted ROM is installed yet.")
        else dialog.setSingleChoiceItems(numbered(roms), roms.indexOfFirst { it.id == current.id }) { d, i ->
            select(roms[i])
            d.dismiss()
        }
        dialog.show()
    }

    private fun addRom(roms: List<Rom>, then: (() -> Unit)? = null) = askName("Name of the new ROM", "") { title ->
        if (roms.isEmpty()) {    // the first one keeps the old folders
            select(Rom(firstRom.id, title))
            then?.invoke()
            return@askName
        }
        val base = title.lowercase().replace(Regex("[^a-z0-9]+"), "_").trim('_').ifEmpty { "rom" }
        val taken = roms.map { it.id } + listOf("main", "test1", "rom")
        val id = (sequenceOf(base) + generateSequence(2) { it + 1 }.map { "${base}_$it" }).first { it !in taken }
        select(Rom(id, title))
        if (then != null) then() else show(title, "Now tap Flash ROM and pick its OTA zip. Each ROM needs about 8 GiB for its data, plus its own size; the space is checked first.")
    }

    // the name the startup menu shows. Before the first install it is kept for that
    private fun nameRom() = listRoms { roms ->
        when (roms.count { !it.incomplete }) {
            0 -> askName("ROM name", current.title) { title ->
                select(Rom(current.id, title))
                show("Name saved", "The startup menu shows $title once the ROM is installed.")
            }
            1 -> { select(roms.first { !it.incomplete }); renameRom() }
            else -> MaterialAlertDialogBuilder(this).setTitle("Rename which ROM?").setNegativeButton("Cancel", null)
                .setItems(numbered(roms)) { _, i -> select(roms[i]); renameRom() }.show()
        }
    }

    private fun renameRom() = askName("New name", current.title) { title ->
        job("Rename") { sh("rename", title).also { if (it.first == 0) runOnUiThread { select(Rom(current.id, title)) } } }
    }

    // the same letters as skytool/src/rom.rs takes
    private fun askName(title: String, old: String, use: (String) -> Unit) {
        val field = TextInputLayout(this).apply { hint = "Up to 24 letters, digits, spaces and . _ + -" }
        val input = TextInputEditText(field.context).apply { isSingleLine = true; setText(old) }
        field.addView(input)
        val frame = FrameLayout(this).apply { setPadding(dp(24), dp(8), dp(24), 0); addView(field) }
        MaterialAlertDialogBuilder(this).setTitle(title).setView(frame).setNegativeButton("Cancel", null)
            .setPositiveButton("OK") { _, _ ->
                val name = input.text.toString().trim().replace(Regex(" +"), " ")
                if (Regex("[A-Za-z0-9._+ -]{1,24}").matches(name)) use(name)
                else show("Cannot use this name", "Use 1 to 24 letters, digits, spaces and . _ + -")
            }.show()
    }

    private fun confirmOnce() = ask("Boot ${current.title} once?", "Restart now",
        "The phone restarts straight into ${current.title}, without the menu or a countdown. The restart after that is a normal one (if the ROM crashes within 90 seconds of this tap, it may be started again). Hold Volume Up while it starts to get the main ROM instead.\n\nNeeds the loader this app installs.\n\nWARNING: if ${current.title} asks for a factory reset or wipe, NEVER accept: it can erase your REAL data.") {
        job("Boot once") { sh("once", "-") }
    }

    // the panel behind the three-line button; the logcat items work while a job runs, the others wait
    private fun menu(): View {
        val box = column().apply { setPadding(dp(12), dp(16), dp(12), dp(24)) }
        box.addView(label("Menu", 22f, R.color.on_bg, true).apply { setPadding(dp(12), dp(8), dp(12), 0) })

        fun group(title: String): LinearLayout {
            box.addView(label(title, 13f, R.color.muted, true).apply { setPadding(dp(12), dp(20), dp(12), dp(8)) })
            val card = column().apply {
                background = shape(R.color.surface, 20)
                setPadding(dp(4), dp(4), dp(4), dp(4))
            }
            box.addView(card)
            return card
        }
        fun LinearLayout.item(image: Int, text: String, ink: Int = R.color.on_bg, run: () -> Unit): View {
            val line = LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(52)
                setPadding(dp(12), dp(8), dp(12), dp(8))
                background = tappable(R.color.surface, 16)
                isFocusable = true
                setOnClickListener { drawer.closeDrawers(); run() }
            }
            line.addView(ImageView(context).apply {
                setImageResource(image)
                imageTintList = ColorStateList.valueOf(getColor(if (ink == R.color.on_bg) R.color.primary else ink))
            }, LinearLayout.LayoutParams(dp(22), dp(22)).apply { marginEnd = dp(14) })
            line.addView(label(text, 15f, ink), LinearLayout.LayoutParams(0, -2, 1f))
            addView(line)
            return line
        }

        val logs = group("Logs")
        // always shown: without a log it says how to get one
        buttons.add(logs.item(R.drawable.ic_save, "Save boot logs (zip)") { saveBootLog() })
        logs.item(R.drawable.ic_share, "Share logcat") { exportLog(true) }
        logs.item(R.drawable.ic_save, "Save logcat") { exportLog(false) }

        val start = group("Boot menu")
        buttons.add(start.item(R.drawable.ic_rom, "ROM name") { nameRom() })
        buttons.add(start.item(R.drawable.ic_loader, "Timer and default ROM") { bootMenu() })

        // off while a job runs, like the main actions
        val advanced = group("Advanced")
        buttons.add(advanced.item(R.drawable.ic_rom, "Several ROMs") { askMulti() })
        buttons.add(advanced.item(R.drawable.ic_save, "Data size") { if (multi) romForSize() else askDataSize() })
        buttons.add(advanced.item(R.drawable.ic_flash, "Change init only") { withRom("Change the init of which ROM?") { pickFile(initFile) } })
        buttons.add(advanced.item(R.drawable.ic_shield, "Magisk Manager") { withRom("Root which ROM?") { magiskMenu() } })
        buttons.add(advanced.item(R.drawable.ic_save, "Boot logging") { withRom("Log the boots of which ROM?") { askLogging() } })
        buttons.add(advanced.item(R.drawable.ic_loader, "Remove loader") { confirmUnload() })
        buttons.add(advanced.item(R.drawable.ic_erase, "Wipe cust", R.color.danger) { confirmWipeCust() })

        return ScrollView(this).apply {
            fitsSystemWindows = true
            isClickable = true
            elevation = dp(16).toFloat()
            val round = dp(28).toFloat()
            // rounded on the side that faces the page
            background = GradientDrawable().apply {
                setColor(getColor(R.color.bg))
                cornerRadii = floatArrayOf(round, round, 0f, 0f, 0f, 0f, round, round)
            }
            addView(box)
        }
    }

    // the zip Build all puts in the app; a build of the app alone by hand can lack it
    private val builtInMagisk by lazy { assets.list("sky")!!.contains("sky-magisk.zip") }

    private fun magiskMenu() {
        val dialog = MaterialAlertDialogBuilder(this).setTitle("Root ${current.title} with Magisk")
            .setMessage("Patches the boot.img of ${current.title} on cust. Your main ROM is not touched. Only the sky Magisk build is accepted.\n\nAfterwards install sky-magisk-app.apk in ${current.title}, not the official app, and CANCEL any \"additional setup\" prompt there. Undo root before Change init or Flash kernel.\n\nNot yet run on a phone.")
            .setPositiveButton("Choose zip") { _, _ -> pickFile(magiskZip) }
            .setNeutralButton("Undo root") { _, _ -> job("Undo root") { sh("unmagisk", "-") } }
        if (builtInMagisk) dialog.setNegativeButton("Use built-in") { _, _ -> job("Root with Magisk") { sh("magisk", "-") } }
        else dialog.setNegativeButton("Cancel", null)
        dialog.show()
    }

    private fun flashRom(ota: String) = job("Flash ROM") {
        val flash = sh("rom", ota)
        // a flash replaces the boot files and vendor, so the logging is put in again
        if (flash.first != 0 || !logging()) return@job flash
        say("Turning boot logging on again...")
        val log = sh("bootlog-on", "-")
        if (log.first == 0) log
        else log.first to log.second + "STOP: the ROM is flashed, but without boot logging: ${log.second.lastOrNull { it.startsWith("STOP") } ?: "it failed"}"
    }

    private fun askFlash(zip: String) = ask("Flash ${File(zip).name} as ${current.title}?", "Flash ROM",
        "The system of ${current.title} will be replaced. Its data is kept (dirty flash); for a different ROM, tap Format ROM data afterwards. Root is not kept: Advanced > Magisk Manager puts it back.\n\nWARNING: the Dualbooted ROM is experimental. An early test boot locked the main ROM and its data had to be wiped. If a factory reset or wipe is requested, NEVER accept: it can erase your REAL data. Back up first.") { flashRom(zip) }

    // of this ROM; a tick in Advanced
    private fun logging(id: String = current.id) = prefs.getBoolean("log_$id", false)

    private fun askLogging() {
        val tick = CheckBox(this).apply { text = "Log every boot of ${current.title}"; isChecked = logging() }
        val frame = FrameLayout(this).apply { setPadding(dp(20), dp(8), dp(20), 0); addView(tick) }
        MaterialAlertDialogBuilder(this).setTitle("Boot logging")
            .setMessage("Saves the kernel log and logcat of each boot, also on user builds, and when it hangs. No reflash needed, and it stays on after Flash ROM.\n\nSELinux stays enforcing. Only the domain the logger runs in is opened, and the kernel's own helpers share it, so turn this off when you are done. Boots take about 1 s longer.\n\nAfter a boot: menu > Save boot logs.\n\nNot yet run on a phone.")
            .setView(frame).setNegativeButton("Cancel", null)
            .setPositiveButton("Apply") { _, _ ->
                val (id, on) = current.id to tick.isChecked
                job("Boot logging") { sh(if (on) "bootlog-on" else "bootlog-off", "-").also { if (it.first == 0) prefs.edit().putBoolean("log_$id", on).apply() } }
            }.show()
    }

    // status.sh menu: "SECONDS DEFAULT", then the ROMs as "NAME TITLE"
    private fun bootMenu() = busy {
        val (code, lines) = try { unpack(); sh("status-menu", "-") } catch (e: Exception) { 1 to listOf("STOP: ${e.message}") }
        val now = lines.firstOrNull()?.split(" ")
        val wait = now?.getOrNull(0)?.toIntOrNull()
        runOnUiThread {
            if (code != 0 || wait == null) show("Cannot read the boot menu", lines.joinToString("\n"))
            else askMenu(wait, now.getOrElse(1) { "main" }, listOf("main" to "Main ROM") + lines.drop(1).map { it.split(" ") }
                .filter { it.size == 2 }.map { (id, t) -> id to if (t == "rom") firstRom.title else t.replace('_', ' ') })
        }
    }

    private fun askMenu(wait: Int, default: String, roms: List<Pair<String, String>>) {
        if (isFinishing || isDestroyed) return
        fun told(s: Int) = if (s == 0) "Wait until I press a button" else "Start by itself after $s s"
        val box = column().apply { setPadding(dp(24), dp(12), dp(24), 0) }
        val text = label(told(wait), 16f, R.color.on_bg, true)
        box.addView(text)
        val bar = SeekBar(this).apply {
            max = 20
            progress = wait.coerceIn(0, 20)
            setPadding(dp(16), dp(16), dp(16), dp(16))
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(s: SeekBar?, n: Int, user: Boolean) { text.text = told(n) }
                override fun onStartTrackingTouch(s: SeekBar?) {}
                override fun onStopTrackingTouch(s: SeekBar?) {}
            })
        }
        box.addView(bar)
        box.addView(label("ROM that starts by itself", 14f, R.color.muted, true), gap(4))
        val group = RadioGroup(this)
        roms.forEachIndexed { i, (_, title) ->
            group.addView(RadioButton(this).apply { id = i + 1; this.text = title; minimumHeight = dp(48) })
        }
        group.check(roms.indexOfFirst { it.first == default }.coerceAtLeast(0) + 1)
        box.addView(group)
        MaterialAlertDialogBuilder(this).setTitle("Boot menu")
            .setMessage("A shorter time starts your phone faster, but leaves less time to press a button.")
            .setView(ScrollView(this).apply { addView(box) })
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save") { _, _ ->
                val id = roms[(group.checkedRadioButtonId - 1).coerceIn(roms.indices)].first
                job("Boot menu") { sh("menu", "${bar.progress} $id") }
            }.show()
    }

    // GiB of the ROM's own /data, used when that is made: first install or Format. Nothing is resized
    private val dataSizes = listOf(8, 16, 24, 32, 48, 64)
    private fun dataGib(id: String = current.id) = prefs.getInt("data_$id", dataSizes[0])

    // also before the first install, when there is no ROM to pick from yet
    private fun romForSize() = listRoms { roms ->
        if (roms.isEmpty()) askDataSize()
        else MaterialAlertDialogBuilder(this).setTitle("Data size of which ROM?").setNegativeButton("Cancel", null)
            .setItems(numbered(roms)) { _, i -> select(roms[i]); askDataSize() }.show()
    }

    private fun askDataSize() {
        var pick = dataSizes.indexOf(dataGib()).coerceAtLeast(0)
        MaterialAlertDialogBuilder(this).setTitle("Data size of ${current.title}, for the next install or format")
            .setSingleChoiceItems(dataSizes.map { "$it GiB" }.toTypedArray(), pick) { _, i -> pick = i }
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save") { _, _ ->
                prefs.edit().putInt("data_${current.id}", dataSizes[pick]).apply()
                show("Data size saved", "${current.title} gets ${dataSizes[pick]} GiB when it is installed for the first time, or with Format ROM data. Data that is already there keeps its size. The space is taken from your main ROM's storage at once.")
            }.show()
    }

    // runs app.sh as root and puts its output straight into a file of ours
    private fun bootlog(mode: String, out: File): Int {
        val cmd = romEnv() + listOf("sh", "$filesDir/sky/app.sh", mode, "-", applicationInfo.nativeLibraryDir)
            .joinToString(" ") { quote(it) }
        return ProcessBuilder("su", "-c", cmd).redirectErrorStream(true).redirectOutput(out).start().waitFor()
    }

    private fun saveBootLog() = busy {
        try {
            unpack()
            File(cacheDir, "logs").mkdirs()
            val text = File(cacheDir, "logs/boot-logs.txt")
            val code = bootlog("bootlog-get", text)
            val error = if (code == 0) null else text.readText().takeLast(500)
            val out = File(cacheDir, "logs/boot-logs.zip")
            if (error == null) zipLogs(text, out)
            text.delete()
            runOnUiThread {
                if (error != null) show("No boot log", error)
                else startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/zip")
                    .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_TITLE, out.name), bootLogFile)
            }
        } catch (e: Exception) {
            runOnUiThread { show("Boot log failed", e.message ?: "unknown error") }
        }
    }

    // bootlog.sh prints the logs one after the other, each after a line "SKYFILE NAME"
    private fun zipLogs(text: File, out: File) = ZipOutputStream(out.outputStream().buffered()).use { zip ->
        var open = false
        text.forEachLine { line ->
            if (line.startsWith("SKYFILE ")) {
                zip.putNextEntry(ZipEntry(line.removePrefix("SKYFILE ")))
                open = true
            } else if (open) zip.write((line + "\n").toByteArray())
        }
    }

    // this app's own log: without root, logcat shows nothing from other apps
    private fun exportLog(share: Boolean) = thread {
        try {
            File(cacheDir, "logs").mkdirs()
            val raw = File(cacheDir, "logcat-raw.txt")
            val out = File(cacheDir, "logs/sky-logcat.txt")
            try {
                ProcessBuilder("logcat", "-d", "-v", "threadtime").redirectErrorStream(true).redirectOutput(raw).start().waitFor()
                // serial numbers, IMEI, MAC and mail addresses and the like are masked. Not cleaned: not given out
                val code = ProcessBuilder("${applicationInfo.nativeLibraryDir}/libskytool.so", "clean-log", raw.path)
                    .redirectOutput(out).start().waitFor()
                if (code != 0) { out.delete(); throw Exception("the log could not be cleaned of personal data") }
            } finally { raw.delete() }
            runOnUiThread {
                if (share) {
                    val uri = FileProvider.getUriForFile(this, "$packageName.logs", out)
                    val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_STREAM, uri)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    startActivity(Intent.createChooser(send, "Share logcat"))
                } else {
                    startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).setType("text/plain")
                        .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_TITLE, out.name), logFile)
                }
            }
        } catch (e: Exception) {
            runOnUiThread { show("Logcat export failed", e.message ?: "unknown error") }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (drawer.isDrawerOpen(Gravity.END)) drawer.closeDrawers() else super.onBackPressed()
    }

    private fun dp(n: Int) = (n * resources.displayMetrics.density).toInt()

    private fun column() = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

    private fun gap(bottom: Int) = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(bottom) }

    private fun label(text: String, sp: Float, color: Int, bold: Boolean = false) = TextView(this).also {
        it.text = text
        it.textSize = sp
        it.setTextColor(getColor(color))
        if (bold) it.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }

    private fun shape(fill: Int, radius: Int) = GradientDrawable().apply {
        setColor(getColor(fill))
        cornerRadius = dp(radius).toFloat()
    }

    private fun tappable(fill: Int, radius: Int) =
        RippleDrawable(ColorStateList.valueOf(getColor(R.color.ripple)), shape(fill, radius), shape(R.color.on_bg, radius))

    // icon, title and one line under it; returns the row and that line. No action: a plain, untappable row
    private fun row(image: Int, title: String, detail: String, ink: Int, fill: Int, run: (() -> Unit)?): Pair<View, TextView> {
        val view = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(68)
            setPadding(dp(16), dp(10), dp(16), dp(10))
        }
        view.addView(ImageView(this).apply {
            setImageResource(image)
            imageTintList = ColorStateList.valueOf(getColor(ink))
        }, LinearLayout.LayoutParams(dp(24), dp(24)).apply { marginEnd = dp(16) })
        val text = column()
        text.addView(label(title, 16f, if (fill == R.color.primary) R.color.on_primary else R.color.on_bg, true))
        val under = label(detail, 13f, if (fill == R.color.primary) R.color.on_primary else R.color.muted)
        text.addView(under)
        view.addView(text, LinearLayout.LayoutParams(0, -2, 1f))
        if (run == null) view.background = shape(fill, 16)
        else {
            view.background = tappable(fill, 16)
            view.isFocusable = true
            view.setOnClickListener { run() }
            buttons.add(view)
        }
        return view to under
    }

    // the system's own file manager (AOSP DocumentsUI)
    private fun pickFile(request: Int) =
        startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE), request)

    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        val uri = data?.data ?: return
        if (result != RESULT_OK) return
        when (request) {
            logFile, bootLogFile -> try {
                val name = if (request == logFile) "logs/sky-logcat.txt" else "logs/boot-logs.zip"
                contentResolver.openOutputStream(uri)!!.use { File(cacheDir, name).inputStream().use { i -> i.copyTo(it) } }
            } catch (e: Exception) { show("Log export failed", e.message ?: "unknown error") }
            romZip -> {
                val zip = path(uri)?.takeIf { it.endsWith(".zip", ignoreCase = true) }
                if (zip == null) {
                    val picked = "${uri.authority} ${uri.lastPathSegment}"
                    Log.i("BootDeck", "cannot use $picked")
                    return show("Cannot use this file", "Pick the ROM's full OTA .zip from internal storage or an SD card.\n\nPicked: $picked")
                }
                askFlash(zip)
            }
            magiskZip -> job("Root with Magisk") { sh("magisk", copy(uri, "magisk.zip")) }
            initFile -> ask("Change the init of ${current.title}?", "Change init", "Put this init into its boot.img on cust? Only the init changes. It must be built for the ROM's Android version, which is NOT checked.") {
                job("Change init") { sh("init", copy(uri, "init-new")) }
            }
            kernelZip -> ask("Flash this kernel?", "Flash kernel", "Flash this kernel zip to ${current.title}? Its kernel is untested until it boots.") {
                job("Flash kernel") { sh("kernel", copy(uri, "kernel.zip")) }
            }
        }
    }

    private fun copy(uri: Uri, name: String): String {
        val out = File(filesDir, name)
        val input = contentResolver.openInputStream(uri) ?: throw Exception("cannot open the file")
        input.use { i -> out.outputStream().use { i.copyTo(it) } }
        return out.path
    }

    // asks the root manager for permission as soon as the app opens
    private fun checkRoot() = thread {
        val ok = try {
            ProcessBuilder("su", "-c", "id -u").redirectErrorStream(true).start()
                .inputStream.bufferedReader().readText().trim() == "0"
        } catch (e: Exception) { false }
        val text = if (ok) "Root access granted" else "No root access. Grant it in your root manager."
        Log.i("BootDeck", text)
        runOnUiThread {
            rootState.text = text
            rootState.setTextColor(getColor(if (ok) R.color.main else R.color.danger))
        }
    }

    // root reads the picked file where it is, so a large OTA is not copied
    private fun path(uri: Uri): String? {
        val id = if (DocumentsContract.isDocumentUri(this, uri)) DocumentsContract.getDocumentId(uri) else ""
        // the system file manager names the volume and file itself: internal, "home" (Documents) or a card's ID
        val real = if (uri.authority == "com.android.externalstorage.documents" && ':' in id) {
            val rest = id.substringAfter(':')
            when (val volume = id.substringBefore(':')) {
                "primary" -> "/storage/emulated/0/$rest"
                "home" -> "/storage/emulated/0/Documents/$rest"
                else -> "/storage/$volume/$rest"
            }
        } else if (id.startsWith("raw:")) id.removePrefix("raw:")
        else try {
            // Downloads and other local providers: ask the kernel which file was opened
            contentResolver.openFileDescriptor(uri, "r")?.use { Os.readlink("/proc/self/fd/${it.fd}") }
        } catch (e: Exception) { null } ?: return null
        for (prefix in listOf("/storage/emulated/0/", "/mnt/user/0/emulated/0/", "/mnt/pass_through/0/emulated/0/", "/data/media/0/"))
            if (real.startsWith(prefix)) return "/data/media/0/" + real.removePrefix(prefix)
        // SD card or USB: FAT/exFAT IDs look like 1A2B-3C4D, NTFS IDs are 16 hex digits
        val card = Regex("^/(?:storage|mnt/media_rw|mnt/user/0|mnt/pass_through/0)/([0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}/.+|[0-9A-Fa-f]{16}/.+)").find(real)
        if (card == null) Log.i("BootDeck", "no path for $real")
        return card?.let { "/mnt/media_rw/" + it.groupValues[1] }
    }

    private fun status(mode: String, name: String, state: TextView) = busy {
        val (code, lines) = try { unpack(); sh(mode, "-") } catch (e: Exception) { 1 to listOf("STOP: ${e.message}") }
        runOnUiThread {
            val answer = if (code == 0) lines.firstOrNull() ?: "Unknown" else "Check failed"
            state.text = answer
            state.setTextColor(getColor(when {
                code != 0 -> R.color.danger
                answer.startsWith("Installed") -> R.color.main
                answer == "Not installed" -> R.color.muted
                else -> R.color.primary
            }))
            val install = mode == "status-loader"
            show("$name status", lines.joinToString("\n"), if (install) "Install loader" else null) {
                ask("Install the loader?", "Install", "Patch the ACTIVE boot slot and flash the loader to it? A backup is saved in Download.") {
                    job("Install loader") { sh("loader", "-") }
                }
            }
        }
    }

    private fun confirmErase() = confirmYes(
        "Erase ${current.title}?", "This deletes ${current.title}, its data and its files in cust. Other ROMs stay. The boot loader stays installed and boots your main ROM. Your main ROM's data is not touched.\n\nType yes to erase.",
        "Erase") { job("Erase ROM") { sh("erase", "-") } }

    private fun confirmUnload() = confirmYes(
        "Remove loader?", "This writes the ACTIVE boot slot without the loader. Root, the Dualbooted ROM and its data are kept. The loader this app installs needs nothing else; an old one (B18 to B23, v0.1) needs a stock boot.img with the same kernel in Download.\n\nType yes to remove.",
        "Remove") { job("Remove loader") { sh("unloader", "-") } }

    private fun confirmFormat() = confirmYes(
        "Format ${current.title}?", "This deletes everything inside ${current.title} (apps, accounts, files and settings) and creates its userdata, metadata and misc again, blank. ${current.title} and the other ROMs stay installed. Your main ROM's data is not touched.\n\nType yes to format.",
        "Format") { job("Format ROM data") { sh("format", "-") } }

    private fun confirmWipeCust() = confirmYes(
        "Wipe cust?", "This deletes EVERY file on the cust partition, including Xiaomi's own files, not only the Dualbooted ROM's. There is no backup and it cannot be undone.\n\nThe Dualbooted ROM will not boot until you flash it again. Data in /data is not deleted.\n\nType yes to wipe.",
        "Wipe") { job("Wipe cust") { sh("wipe-cust", "-") } }

    private fun confirmYes(title: String, message: String, action: String, run: () -> Unit) {
        val field = TextInputLayout(this).apply { hint = "Type yes" }
        val input = TextInputEditText(field.context).apply { isSingleLine = true }
        field.addView(input)
        val frame = FrameLayout(this).apply { setPadding(dp(24), dp(8), dp(24), 0); addView(field) }
        val dialog = MaterialAlertDialogBuilder(this)
            .setTitle(title)
            .setMessage(message)
            .setView(frame)
            .setNegativeButton("Cancel", null)
            .setPositiveButton(action) { _, _ -> run() }
            .show()
        val erase = dialog.getButton(DialogInterface.BUTTON_POSITIVE)
        erase.isEnabled = false
        input.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                erase.isEnabled = s.toString().trim().equals("yes", ignoreCase = true)
            }
        })
    }

    private fun ask(title: String, action: String, text: String, yes: () -> Unit) {
        MaterialAlertDialogBuilder(this).setTitle(title).setMessage(text).setNegativeButton("Cancel", null)
            .setPositiveButton(action) { _, _ -> yes() }.show()
    }

    private fun show(title: String, text: String, extra: String? = null, run: () -> Unit = {}) {
        if (isFinishing || isDestroyed) return
        val dialog = MaterialAlertDialogBuilder(this).setTitle(title).setMessage(text).setPositiveButton("OK", null)
        if (extra != null) dialog.setNeutralButton(extra) { _, _ -> run() }
        dialog.show()
    }

    private fun say(text: String) {
        Log.i("BootDeck", text)
        runOnUiThread { log.append(text + "\n") }
    }

    private fun showProgress(line: String) {
        val parts = line.split(" ")
        val done = parts.getOrNull(1)?.toLongOrNull() ?: return
        val total = parts.getOrNull(2)?.toLongOrNull()?.takeIf { it > 0 } ?: return
        runOnUiThread {
            progress.visibility = View.VISIBLE
            progress.progress = (done * 100 / total).toInt().coerceIn(0, 100)
            percent.text = "${progress.progress}%"
        }
    }

    // one task at a time: the buttons stay off until it ends
    private fun busy(work: () -> Unit) {
        buttons.forEach { it.isEnabled = false; it.alpha = 0.5f }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        thread {
            // a recreated activity has new buttons: its work must wait for a flash that still runs
            synchronized(rootWork) { work() }
            runOnUiThread {
                progress.visibility = View.GONE
                buttons.forEach { it.isEnabled = true; it.alpha = 1f }
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
    }

    private fun job(name: String, work: () -> Pair<Int, List<String>>) {
        log.text = ""
        percent.text = ""
        jobTitle.text = name
        jobCard.visibility = View.VISIBLE
        busy {
            val (code, lines) = try { unpack(); work() } catch (e: Exception) { 1 to listOf("STOP: ${e.message}") }
            say(if (code == 0) "DONE" else "FAILED (exit $code)")
            val why = lines.lastOrNull { it.startsWith("STOP") } ?: lines.takeLast(5).joinToString("\n")
            runOnUiThread {
                for (state in listOf(romState, loaderState)) {
                    state.text = "Tap to check"
                    state.setTextColor(getColor(R.color.muted))
                }
                jobTitle.text = if (code == 0) "$name: done" else "$name: failed"
                percent.text = ""
                if (code == 0) show("$name: done", lines.takeLast(3).joinToString("\n"))
                else show("$name: FAILED", why)
            }
        }
    }

    private fun unpack() {
        val dir = File(filesDir, "sky")
        File(dir, "lib").mkdirs()
        for (name in assets.list("sky")!!) {
            val out = File(dir, if (name.endsWith(".zip")) "lib/$name" else name)
            assets.open("sky/$name").use { i -> out.outputStream().use { i.copyTo(it) } }
        }
    }

    // which ROM the scripts work on (tools/rom.sh), and its name if it is a new one
    private fun romEnv() = "SKY_DATA_MIB=${dataGib() * 1024} SKY_ROM=${quote(current.id)} SKY_TITLE=${quote(if (current.title == firstRom.title) "rom" else current.title)} "

    private fun quote(s: String) = "'" + s.replace("'", "'\\''") + "'"

    private fun sh(mode: String, target: String): Pair<Int, List<String>> {
        val cmd = romEnv() + listOf("sh", "$filesDir/sky/app.sh", mode, target, applicationInfo.nativeLibraryDir)
            .joinToString(" ") { quote(it) }
        val p = ProcessBuilder("su", "-c", cmd).redirectErrorStream(true).start()
        val lines = mutableListOf<String>()
        val quiet = mode.startsWith("status")
        p.inputStream.bufferedReader().forEachLine {
            // "AERA_PROGRESS done total" from the ripper drives the bar and is not logged
            if (it.startsWith("AERA_PROGRESS ")) showProgress(it)
            else {
                lines.add(it)
                if (quiet) Log.i("BootDeck", it) else { runOnUiThread { progress.visibility = View.GONE; percent.text = "" }; say(it) }
            }
        }
        return p.waitFor() to lines
    }
}
