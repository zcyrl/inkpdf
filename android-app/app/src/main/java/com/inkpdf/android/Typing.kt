package com.inkpdf.android

import android.content.Context
import android.text.Editable
import android.text.InputType
import android.text.Selection
import android.text.SpannableStringBuilder
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.ExtractedText
import android.view.inputmethod.ExtractedTextRequest
import android.view.inputmethod.InputMethodManager
import org.json.JSONObject

/**
 * The keyboard's side of the open text.
 *
 * Keyboards read and rewrite text at will and expect an answer at once, so
 * they work on a copy here. Every change is sent to the engine as a numbered
 * replacement. The engine reports the text it ended up with together with the
 * last number it handled; when nothing is on its way any more, its version
 * wins.
 */
class Typing(private val view: View, private val link: EngineLink) {
    var active = false
        private set
    private var multiline = true
    private val text: Editable = SpannableStringBuilder()
    private var batch = 0
    /** A report that came in the middle of the keyboard's changes. */
    private var late: JSONObject? = null
    private var sent = ""
    private var sentFrom = 0
    private var sentTo = 0

    private val keyboard = view.context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager

    /** Set while the keyboard should be up. The text may only open afterwards. */
    private var wanted = false

    fun show() {
        wanted = true
        if (active) raise()
    }

    /** Android ignores this unless the view accepts text at that moment. */
    private fun raise() {
        view.requestFocus()
        view.post { if (active && wanted) keyboard.showSoftInput(view, 0) }
    }

    fun hide() {
        wanted = false
        keyboard.hideSoftInputFromWindow(view.windowToken, 0)
    }

    /** The engine's report on the open text. */
    fun update(json: JSONObject) {
        val was = active
        if (was && batch > 0 && json.optBoolean("active")) {
            // The keyboard is halfway through a change that was not sent yet.
            // Taking the engine's text now would throw those letters away.
            late = json
            return
        }
        late = null
        active = json.optBoolean("active")
        if (!active) {
            if (was) {
                replace("", 0, 0)
                keyboard.restartInput(view)
            }
            return
        }
        if (was && json.optInt("seq") < number) return      // older than what was typed since
        multiline = json.optBoolean("multiline", true)
        val fresh = json.getString("text")
        val from = json.getInt("from")
        val to = json.getInt("to")
        if (!was || fresh != text.toString()) {
            replace(fresh, from, to)
            keyboard.restartInput(view)
            if (!was && wanted) raise()
        } else if (from != start() || to != end()) {
            sentFrom = from
            sentTo = to
            Selection.setSelection(text, from.coerceIn(0, text.length), to.coerceIn(0, text.length))
            report()
        }
    }

    private fun replace(fresh: String, from: Int, to: Int) {
        BaseInputConnection.removeComposingSpans(text)
        text.replace(0, text.length, fresh)
        Selection.setSelection(text, from.coerceIn(0, fresh.length), to.coerceIn(0, fresh.length))
        sent = fresh
        sentFrom = from
        sentTo = to
    }

    private fun start() = minOf(Selection.getSelectionStart(text), Selection.getSelectionEnd(text)).coerceAtLeast(0)
    private fun end() = maxOf(Selection.getSelectionStart(text), Selection.getSelectionEnd(text)).coerceAtLeast(0)

    private fun report() = keyboard.updateSelection(view, start(), end(),
        BaseInputConnection.getComposingSpanStart(text), BaseInputConnection.getComposingSpanEnd(text))

    /** Sends whatever the keyboard changed since the last time. */
    private fun sync() {
        if (batch > 0 || !active) return
        val now = text.toString()
        textChange(sent, now, end())?.let { change ->
            link.send("edit", "seq" to ++number, "start" to change.start, "end" to change.end,
                "text" to change.text)
            sent = now
            sentFrom = change.start + change.text.length
            sentTo = sentFrom
        }
        if (start() != sentFrom || end() != sentTo) {
            sentFrom = start()
            sentTo = end()
            link.send("caret", "seq" to ++number, "start" to sentFrom, "end" to sentTo)
        }
        report()
    }

    /** Backspace on a real keyboard. */
    fun erase() {
        if (!active) return
        if (start() == end() && start() > 0) {
            val back = Character.charCount(Character.codePointBefore(text, start()))
            text.delete(start() - back, start())
        } else {
            text.delete(start(), end())
        }
        sync()
    }

    /** Text from a real keyboard goes the same way as from the one on screen. */
    fun type(letters: String) {
        if (!active) return
        BaseInputConnection.removeComposingSpans(text)
        text.replace(start(), end(), letters)
        sync()
    }

    fun connect(info: EditorInfo): BaseInputConnection {
        info.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or
            InputType.TYPE_TEXT_FLAG_AUTO_CORRECT or
            (if (multiline) InputType.TYPE_TEXT_FLAG_MULTI_LINE else 0)
        info.imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN or
            (if (multiline) EditorInfo.IME_ACTION_NONE else EditorInfo.IME_ACTION_DONE)
        info.initialSelStart = start()
        info.initialSelEnd = end()
        batch = 0
        // A new connection never ends the old one's batch.
        if (late != null) view.post { if (batch == 0) late?.let(::update) }
        return Connection()
    }

    private inner class Connection : BaseInputConnection(view, true) {
        override fun getEditable(): Editable = text

        override fun beginBatchEdit(): Boolean {
            batch++
            return true
        }

        override fun endBatchEdit(): Boolean {
            if (batch > 0) batch--
            sync()
            if (batch == 0) late?.let(::update)
            return batch > 0
        }

        private inline fun changed(action: () -> Boolean): Boolean = action().also { sync() }

        override fun commitText(value: CharSequence, position: Int) =
            changed { super.commitText(value, position) }

        override fun setComposingText(value: CharSequence, position: Int) =
            changed { super.setComposingText(value, position) }

        override fun setComposingRegion(start: Int, end: Int) =
            changed { super.setComposingRegion(start, end) }

        override fun finishComposingText() = changed { super.finishComposingText() }

        override fun deleteSurroundingText(before: Int, after: Int) =
            changed { super.deleteSurroundingText(before, after) }

        override fun deleteSurroundingTextInCodePoints(before: Int, after: Int) =
            changed { super.deleteSurroundingTextInCodePoints(before, after) }

        override fun setSelection(start: Int, end: Int) =
            changed { super.setSelection(start, end) }

        override fun performEditorAction(action: Int): Boolean {
            type("\n")
            return true
        }

        override fun performContextMenuAction(id: Int): Boolean {
            val key = when (id) {
                android.R.id.selectAll -> "A"
                android.R.id.copy -> "C"
                android.R.id.cut -> "X"
                android.R.id.paste -> "V"
                else -> return false
            }
            shortcut(key)
            return true
        }

        override fun getExtractedText(request: ExtractedTextRequest?, flags: Int) = ExtractedText().also {
            it.text = text.toString()
            it.selectionStart = start()
            it.selectionEnd = end()
        }
    }

    /** Ctrl + a letter, done by the engine. Paste brings the clipboard along. */
    var shortcut: (String) -> Unit = {}

    private companion object {
        /** Shared by all views: the engine only knows one series of edits. */
        var number = 0
    }
}
