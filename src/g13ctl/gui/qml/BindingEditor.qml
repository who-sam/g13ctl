import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Edits what one key does. Every valid change is saved at once; an incomplete
// or invalid draft is shown but not written, and the key keeps its old binding.
Rectangle {
    id: ed
    property string keyName: "G1"
    property var draft: ({ type: "none" })
    property string error: ""
    readonly property var current: backend.profile.bindings[keyName]
    readonly property bool stickReserved: keyName === "STICK_PRESS" && backend.profile.stickMode === "lcd"
    readonly property bool typing: comboField.activeFocus || textArea.activeFocus || cmdField.activeFocus
    readonly property string savedJson: current ? JSON.stringify(current.spec) : JSON.stringify({ type: "none" })

    color: theme.surface
    radius: theme.radius
    border.color: theme.border

    function zone(k) {
        if (k.startsWith("L")) return qsTr("Button under the LCD")
        if (k === "STICK_PRESS") return qsTr("Thumbstick click")
        if (k === "STICK_LEFT") return qsTr("Thumb button beside the stick")
        if (k === "STICK_DOWN") return qsTr("Thumb button below the stick")
        var n = parseInt(k.substring(1))
        if (n <= 7) return qsTr("Top row")
        if (n <= 14) return qsTr("Home row")
        if (n <= 19) return qsTr("Third row")
        return qsTr("Bottom row")
    }

    function clone(o) { return JSON.parse(JSON.stringify(o)) }

    function load(force) {
        var spec = current ? clone(current.spec) : { type: "none" }
        if (!force && typing && spec.type === draft.type) return
        if (force || JSON.stringify(spec) !== JSON.stringify(draft)) {
            draft = spec
            error = ""
        }
    }
    onKeyNameChanged: { capture.stop(); load(true) }
    Component.onCompleted: load(true)
    Connections {
        target: backend
        function onConfigChanged() { ed.load(false) }
    }

    function incomplete(d) {
        if (d.type === "key") return !d.keys
        if (d.type === "text") return !d.text
        if (d.type === "cmd") return !d.cmd || d.cmd.trim() === ""
        if (d.type === "macro") return !d.steps || d.steps.length === 0
        return false
    }

    function push() {
        if (incomplete(draft)) { error = ""; return }
        var err = backend.validate(draft)
        if (err !== "") { error = err; return }
        error = backend.setBinding(keyName, draft)
    }

    function setType(t) {
        if (t === draft.type) return
        var d = { type: t }
        if (t === "key") d.keys = ""
        if (t === "text") d.text = ""
        if (t === "cmd") d.cmd = ""
        if (t === "macro") { d.steps = []; d.repeat = "once" }
        if (t === "profile") d.name = "next"
        if (t === "lcd") d.screen = "next"
        draft = d
        push()
        if (t === "key") capture.start()
    }

    function setField(f, v) {
        var d = clone(draft)
        d[f] = v
        draft = d
    }

    function setSteps(steps) { setField("steps", steps); push() }

    Timer { id: debounce; interval: 600; onTriggered: ed.push() }

    ScrollView {
        id: scroller
        anchors.fill: parent
        anchors.margins: 1
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroller.availableWidth
            spacing: 16

            // ---- header
            RowLayout {
                Layout.fillWidth: true
                Layout.margins: 18
                Layout.bottomMargin: 0
                spacing: 12
                Rectangle {
                    implicitWidth: Math.max(52, keyLabel.implicitWidth + 20)
                    implicitHeight: 44
                    radius: Math.min(theme.radius + 2, 10)
                    color: theme.accent
                    Text {
                        id: keyLabel
                        anchors.centerIn: parent
                        text: ed.keyName.replace("STICK_", "")
                        color: theme.accentForeground
                        font.pixelSize: 17
                        font.weight: Font.Bold
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        text: ed.zone(ed.keyName)
                        color: theme.foreground
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: ed.current ? qsTr("Now: %1").arg(ed.current.label) : qsTr("Not bound in “%1”").arg(backend.profile.name)
                        color: theme.dim
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                }
            }

            Rectangle {
                visible: ed.stickReserved
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                implicitHeight: reservedText.implicitHeight + 20
                radius: theme.radius
                color: Qt.rgba(theme.yellow.r, theme.yellow.g, theme.yellow.b, 0.12)
                border.color: Qt.rgba(theme.yellow.r, theme.yellow.g, theme.yellow.b, 0.5)
                Text {
                    id: reservedText
                    anchors.fill: parent
                    anchors.margins: 10
                    wrapMode: Text.WordWrap
                    color: theme.foreground
                    font.pixelSize: 12
                    text: qsTr("In LCD-navigation stick mode, clicking the stick selects on the LCD. A binding here only runs when this profile's stick mode is Mouse, WASD, Arrows or Off.")
                }
            }

            // ---- type picker
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                spacing: 8
                SectionLabel { text: qsTr("Action") }
                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    Repeater {
                        model: backend.bindingTypes
                        delegate: Chip {
                            required property var modelData
                            text: modelData.label
                            checked: ed.draft.type === modelData.id
                            onClicked: ed.setType(modelData.id)
                        }
                    }
                }
            }

            // ---- per-type editors
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                spacing: 12

                // none
                Text {
                    visible: ed.draft.type === "none"
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: theme.dim
                    font.pixelSize: 13
                    text: qsTr("This key does nothing in this profile. Pick an action above.")
                }

                // key ---------------------------------------------------
                ColumnLayout {
                    visible: ed.draft.type === "key"
                    Layout.fillWidth: true
                    spacing: 10
                    SectionLabel { text: qsTr("Keys sent while %1 is held").arg(ed.keyName) }
                    Rectangle {
                        id: capture
                        property bool on: false
                        property string pending: ""
                        function start() { on = true; pending = ""; forceActiveFocus() }
                        function stop() { on = false; pending = "" }
                        function finish(c) {
                            on = false
                            pending = ""
                            if (c !== "") { ed.setField("keys", c); ed.push() }
                        }
                        function isModifier(k) {
                            return k === Qt.Key_Shift || k === Qt.Key_Control || k === Qt.Key_Alt
                                || k === Qt.Key_Meta || k === Qt.Key_AltGr || k === Qt.Key_Super_L || k === Qt.Key_Super_R
                        }
                        Layout.fillWidth: true
                        implicitHeight: 64
                        radius: theme.radius
                        color: on ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12) : theme.surfaceAlt
                        border.width: on ? 2 : 1
                        border.color: on ? theme.accent : theme.border
                        activeFocusOnTab: true
                        onActiveFocusChanged: if (!activeFocus) stop()

                        Keys.onShortcutOverride: (event) => { event.accepted = capture.on }
                        Keys.onPressed: (event) => {
                            if (!capture.on) {
                                if (event.key === Qt.Key_Space || event.key === Qt.Key_Return) { capture.start(); event.accepted = true }
                                return
                            }
                            event.accepted = true
                            if (event.key === Qt.Key_Escape && event.modifiers === Qt.NoModifier) { capture.stop(); return }
                            var c = backend.comboFromKey(event.nativeScanCode, event.key, event.modifiers)
                            if (capture.isModifier(event.key)) capture.pending = c
                            else capture.finish(c)
                        }
                        Keys.onReleased: (event) => {
                            if (capture.on && capture.isModifier(event.key) && capture.pending !== "") {
                                event.accepted = true
                                capture.finish(capture.pending)
                            }
                        }

                        Column {
                            anchors.centerIn: parent
                            spacing: 3
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: capture.on ? (capture.pending !== "" ? capture.pending + " + …" : qsTr("Press a key or combination…"))
                                                 : (ed.draft.keys ? ed.draft.keys : qsTr("Click to record keys"))
                                color: capture.on ? theme.accent : (ed.draft.keys ? theme.foreground : theme.dim)
                                font.pixelSize: capture.on || !ed.draft.keys ? 14 : 18
                                font.weight: Font.DemiBold
                                font.family: ed.draft.keys && !capture.on ? "monospace" : ""
                            }
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: capture.on ? qsTr("Esc cancels") : qsTr("Click to record a new combination")
                                visible: capture.on || !!ed.draft.keys
                                color: theme.dim
                                font.pixelSize: 11
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: capture.on ? capture.stop() : capture.start()
                        }
                    }
                    TextField {
                        id: comboField
                        Layout.fillWidth: true
                        placeholderText: qsTr("…or type it, e.g. ctrl+shift+t")
                        text: ed.draft.keys || ""
                        font.family: "monospace"
                        Material.roundedScale: Material.SmallScale
                        onTextEdited: { ed.setField("keys", text); debounce.restart() }
                        onEditingFinished: { debounce.stop(); ed.push() }
                    }
                    Repeater {
                        model: backend.keyPresets
                        delegate: ColumnLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 6
                            SectionLabel { text: modelData.group }
                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                Repeater {
                                    model: modelData.items
                                    delegate: Chip {
                                        required property var modelData
                                        text: modelData[0]
                                        checked: ed.draft.keys === modelData[1]
                                        onClicked: { ed.setField("keys", modelData[1]); ed.push() }
                                    }
                                }
                            }
                        }
                    }
                }

                // text --------------------------------------------------
                ColumnLayout {
                    visible: ed.draft.type === "text"
                    Layout.fillWidth: true
                    spacing: 8
                    SectionLabel { text: qsTr("Text to type") }
                    ScrollView {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 110
                        TextArea {
                            id: textArea
                            text: ed.draft.text || ""
                            wrapMode: TextEdit.Wrap
                            placeholderText: qsTr("Hello there!")
                            onTextChanged: if (activeFocus) { ed.setField("text", text); debounce.restart() }
                            onActiveFocusChanged: if (!activeFocus && debounce.running) { debounce.stop(); ed.push() }
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: theme.dim
                        font.pixelSize: 11
                        text: qsTr("Typed with a US keyboard layout. Use a Command binding with wtype for other scripts.")
                    }
                }

                // cmd ---------------------------------------------------
                ColumnLayout {
                    visible: ed.draft.type === "cmd"
                    Layout.fillWidth: true
                    spacing: 8
                    SectionLabel { text: qsTr("Shell command") }
                    RowLayout {
                        Layout.fillWidth: true
                        TextField {
                            id: cmdField
                            Layout.fillWidth: true
                            text: ed.draft.cmd || ""
                            placeholderText: qsTr("e.g. omarchy-launch-browser")
                            font.family: "monospace"
                            onTextEdited: { ed.setField("cmd", text); debounce.restart() }
                            onEditingFinished: { if (debounce.running) { debounce.stop(); ed.push() } }
                        }
                        Button {
                            text: qsTr("Run")
                            flat: true
                            enabled: (ed.draft.cmd || "").trim() !== ""
                            onClicked: backend.testCommand(ed.draft.cmd)
                        }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: backend.cmdPresets
                            delegate: Chip {
                                required property var modelData
                                text: modelData[0]
                                checked: ed.draft.cmd === modelData[1]
                                onClicked: { ed.setField("cmd", modelData[1]); ed.push() }
                            }
                        }
                    }
                }

                // macro -------------------------------------------------
                ColumnLayout {
                    visible: ed.draft.type === "macro"
                    Layout.fillWidth: true
                    spacing: 10
                    SectionLabel { text: qsTr("Repeat") }
                    Segmented {
                        Layout.fillWidth: true
                        model: [{ id: "once", label: qsTr("Once") }, { id: "while_held", label: qsTr("While held") }, { id: "toggle", label: qsTr("Toggle") }]
                        current: ed.draft.repeat || "once"
                        onPicked: (id) => { ed.setField("repeat", id); ed.push() }
                    }
                    SectionLabel { text: qsTr("Steps") }
                    Text {
                        visible: !ed.draft.steps || ed.draft.steps.length === 0
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: theme.dim
                        font.pixelSize: 12
                        text: qsTr("No steps yet. Add some below, or press MR on the G13, then this key, type the macro, and press MR again.")
                    }
                    Repeater {
                        model: ed.draft.steps || []
                        delegate: RowLayout {
                            id: stepRow
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            spacing: 6
                            Text {
                                text: (stepRow.index + 1) + "."
                                color: theme.dim
                                font.pixelSize: 12
                                Layout.preferredWidth: 20
                            }
                            ComboBox {
                                Layout.preferredWidth: 92
                                model: backend.macroOps
                                currentIndex: backend.macroOps.indexOf(stepRow.modelData[0])
                                onActivated: (i) => {
                                    var s = ed.clone(ed.draft.steps)
                                    var op = backend.macroOps[i]
                                    s[stepRow.index] = [op, op === "sleep" ? 50 : (op === "text" ? "" : "")]
                                    ed.setField("steps", s)
                                    if (op === "sleep") ed.push()
                                }
                            }
                            TextField {
                                Layout.fillWidth: true
                                text: String(stepRow.modelData[1])
                                placeholderText: stepRow.modelData[0] === "sleep" ? qsTr("ms") : (stepRow.modelData[0] === "text" ? qsTr("text") : qsTr("keys"))
                                font.family: "monospace"
                                onEditingFinished: {
                                    var s = ed.clone(ed.draft.steps)
                                    var v = stepRow.modelData[0] === "sleep" ? (parseInt(text) || 0) : text
                                    if (s[stepRow.index][1] === v) return
                                    s[stepRow.index][1] = v
                                    ed.setSteps(s)
                                }
                            }
                            ToolButton {
                                text: "✕"
                                onClicked: {
                                    var s = ed.clone(ed.draft.steps)
                                    s.splice(stepRow.index, 1)
                                    ed.setSteps(s)
                                }
                            }
                        }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Chip { text: qsTr("+ Tap key"); onClicked: { var s = ed.clone(ed.draft.steps || []); s.push(["tap", ""]); ed.setField("steps", s) } }
                        Chip { text: qsTr("+ Type text"); onClicked: { var s = ed.clone(ed.draft.steps || []); s.push(["text", ""]); ed.setField("steps", s) } }
                        Chip { text: qsTr("+ Wait"); onClicked: { var s = ed.clone(ed.draft.steps || []); s.push(["sleep", 50]); ed.setSteps(s) } }
                        Chip { text: qsTr("+ Hold"); onClicked: { var s = ed.clone(ed.draft.steps || []); s.push(["down", ""]); ed.setField("steps", s) } }
                        Chip { text: qsTr("+ Release"); onClicked: { var s = ed.clone(ed.draft.steps || []); s.push(["up", ""]); ed.setField("steps", s) } }
                    }
                }

                // profile -----------------------------------------------
                ColumnLayout {
                    visible: ed.draft.type === "profile"
                    Layout.fillWidth: true
                    spacing: 8
                    SectionLabel { text: qsTr("Switch to profile") }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Chip {
                            text: qsTr("Next profile")
                            checked: ed.draft.name === "next"
                            onClicked: { ed.setField("name", "next"); ed.push() }
                        }
                        Repeater {
                            model: backend.profileNames
                            delegate: Chip {
                                required property string modelData
                                text: modelData
                                checked: ed.draft.name === modelData
                                onClicked: { ed.setField("name", modelData); ed.push() }
                            }
                        }
                    }
                }

                // lcd ---------------------------------------------------
                ColumnLayout {
                    visible: ed.draft.type === "lcd"
                    Layout.fillWidth: true
                    spacing: 8
                    SectionLabel { text: qsTr("Show on the LCD") }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: backend.lcdTargets
                            delegate: Chip {
                                required property var modelData
                                text: modelData.label
                                checked: ed.draft.screen === modelData.id
                                onClicked: { ed.setField("screen", modelData.id); ed.push() }
                            }
                        }
                    }
                }
            }

            // ---- status
            Rectangle {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                Layout.bottomMargin: 18
                implicitHeight: statusText.implicitHeight + 16
                radius: theme.radius
                readonly property bool bad: ed.error !== ""
                readonly property bool pending: !bad && ed.incomplete(ed.draft)
                readonly property bool saved: !bad && !pending && JSON.stringify(ed.draft) === ed.savedJson
                color: bad ? Qt.rgba(theme.red.r, theme.red.g, theme.red.b, 0.12) : "transparent"
                border.color: bad ? theme.red : "transparent"
                Text {
                    id: statusText
                    anchors.fill: parent
                    anchors.margins: 8
                    wrapMode: Text.WordWrap
                    font.pixelSize: 12
                    color: parent.bad ? theme.red : (parent.saved ? theme.green : theme.dim)
                    text: parent.bad ? ed.error
                        : parent.pending ? (ed.current ? qsTr("Incomplete — %1 still does: %2").arg(ed.keyName).arg(ed.current.label)
                                                       : qsTr("Fill this in to bind %1").arg(ed.keyName))
                        : parent.saved ? qsTr("✓ Saved")
                        : qsTr("Saving…")
                }
            }
        }
    }
}
