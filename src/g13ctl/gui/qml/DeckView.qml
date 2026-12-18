import QtQuick
import QtQuick.Controls
import G13 1.0

// The G13 drawn to scale in "units": every key is placed on a fixed grid and the
// whole deck scales to the space it gets.
Item {
    id: deck
    property string selectedKey: "G1"
    signal keyPicked(string key)

    readonly property real gridW: 11.0
    readonly property real gridH: 9.3
    readonly property real u: Math.max(12, Math.min(width / gridW, height / gridH))
    readonly property real ox: (width - gridW * u) / 2
    readonly property real oy: (height - gridH * u) / 2
    readonly property var bindings: backend.profile.bindings
    readonly property var pressed: backend.pressedKeys
    readonly property real step: 1.42

    function b(k) { return bindings[k] }
    function isDown(k) { return pressed.indexOf(k) >= 0 }

    // G-key grid: [key, col, row, widthInUnits]
    readonly property var gkeys: {
        var out = []
        for (let i = 0; i < 7; i++) out.push(["G" + (i + 1), i, 0, 1.3])
        for (let j = 0; j < 7; j++) out.push(["G" + (j + 8), j, 1, 1.3])
        for (let k = 0; k < 5; k++) out.push(["G" + (k + 15), k + 1, 2, 1.3])
        out.push(["G20", 2, 3, 1.3])
        out.push(["G21", 3, 3, 1.3])
        out.push(["G22", 4, 3, 1.8])
        return out
    }

    Menu {
        id: keyMenu
        property string key: ""
        MenuItem {
            text: qsTr("Clear %1").arg(keyMenu.key)
            enabled: deck.b(keyMenu.key) !== undefined
            onTriggered: backend.clearBinding(keyMenu.key)
        }
    }

    function click(k, mouse) {
        deck.keyPicked(k)
        if (mouse && mouse.button === Qt.RightButton) {
            keyMenu.key = k
            keyMenu.popup()
        }
    }

    // LCD with bezel; clicking it shows the next screen
    Rectangle {
        x: deck.ox + 1.55 * deck.u
        y: deck.oy
        width: 6.3 * deck.u
        height: 1.95 * deck.u
        radius: Math.min(theme.radius + 4, 12)
        color: theme.light ? "#2a2c31" : "#0c0d10"
        border.color: theme.border
        LcdView {
            anchors.fill: parent
            anchors.margins: 0.16 * deck.u
            frame: backend.frame
            tint: backend.profile.color
            backgroundColor: parent.color
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: backend.nav("down")
            ToolTip.visible: containsMouse
            ToolTip.delay: 600
            ToolTip.text: qsTr("Live LCD — click for the next screen")
            hoverEnabled: true
        }
    }

    // Backlight toggle
    KeyCap {
        x: deck.ox + 8.2 * deck.u
        y: deck.oy + 0.15 * deck.u
        width: 1.25 * deck.u
        height: 0.62 * deck.u
        keyName: "LIGHT"
        caption: qsTr("☀ LIGHT")
        reserved: true
        forceCompact: true
        pressed: deck.isDown("LIGHT") || !backend.backlight
        onClicked: backend.toggleBacklight()
        ToolTip.visible: false
    }

    // L1..L5
    Repeater {
        model: 5
        delegate: KeyCap {
            required property int index
            readonly property string k: "L" + (index + 1)
            x: deck.ox + (1.55 + index * 1.28) * deck.u
            y: deck.oy + 2.12 * deck.u
            width: 1.18 * deck.u
            height: 0.85 * deck.u
            keyName: k
            label: deck.b(k) ? deck.b(k).label : ""
            kind: deck.b(k) ? deck.b(k).type : "none"
            selected: deck.selectedKey === k
            pressed: deck.isDown(k)
            onClicked: (mouse) => deck.click(k, mouse)
        }
    }

    // M1..M3 (profile banks) and MR (record)
    Repeater {
        model: 4
        delegate: KeyCap {
            required property int index
            readonly property bool isMr: index === 3
            readonly property string slotName: isMr ? "" : (backend.slots[index] || "")
            x: deck.ox + (1.55 + index * 1.6) * deck.u
            y: deck.oy + 3.1 * deck.u
            width: 1.48 * deck.u
            height: 0.66 * deck.u
            keyName: isMr ? "MR" : "M" + (index + 1)
            caption: keyName
            reserved: true
            forceCompact: true
            pressed: deck.isDown(keyName)
                     || (isMr ? backend.recording !== "idle" : (slotName !== "" && slotName === backend.activeProfile))
            onClicked: isMr ? backend.toggleRecording() : backend.activateSlot(index)
            Text {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.rightMargin: 8
                width: parent.width - Math.max(28, parent.width * 0.4)
                horizontalAlignment: Text.AlignRight
                elide: Text.ElideRight
                text: parent.isMr ? (backend.recording !== "idle" ? qsTr("● REC") : qsTr("record"))
                                  : (parent.slotName !== "" ? parent.slotName : "—")
                color: parent.isMr && backend.recording !== "idle" ? theme.red : theme.foreground
                font.pixelSize: Math.max(11, Math.min(14, deck.u * 0.22))
            }
        }
    }

    // G1..G22
    Repeater {
        model: deck.gkeys
        delegate: KeyCap {
            required property var modelData
            readonly property string k: modelData[0]
            x: deck.ox + (0.1 + modelData[1] * deck.step) * deck.u
            y: deck.oy + (4.05 + modelData[2] * 1.12) * deck.u
            width: modelData[3] * deck.u
            height: 1.0 * deck.u
            keyName: k
            label: deck.b(k) ? deck.b(k).label : ""
            kind: deck.b(k) ? deck.b(k).type : "none"
            selected: deck.selectedKey === k
            pressed: deck.isDown(k)
            onClicked: (mouse) => deck.click(k, mouse)
        }
    }

    // Thumb cluster
    KeyCap {
        x: deck.ox + 7.95 * deck.u
        y: deck.oy + 7.41 * deck.u
        width: 1.05 * deck.u
        height: 1.0 * deck.u
        keyName: "STICK_LEFT"
        caption: qsTr("LEFT")
        label: deck.b(keyName) ? deck.b(keyName).label : ""
        kind: deck.b(keyName) ? deck.b(keyName).type : "none"
        selected: deck.selectedKey === keyName
        pressed: deck.isDown(keyName)
        onClicked: (mouse) => deck.click(keyName, mouse)
    }
    StickPad {
        x: deck.ox + 9.15 * deck.u
        y: deck.oy + 6.55 * deck.u
        width: 1.75 * deck.u
        height: width
        stickX: backend.stickX
        stickY: backend.stickY
        deadzone: backend.profile.deadzone
        selected: deck.selectedKey === "STICK_PRESS"
        pressed: deck.isDown("STICK_PRESS")
        onClicked: deck.keyPicked("STICK_PRESS")
    }
    KeyCap {
        x: deck.ox + 9.2 * deck.u
        y: deck.oy + 8.45 * deck.u
        width: 1.65 * deck.u
        height: 0.82 * deck.u
        keyName: "STICK_DOWN"
        caption: qsTr("DOWN")
        label: deck.b(keyName) ? deck.b(keyName).label : ""
        kind: deck.b(keyName) ? deck.b(keyName).type : "none"
        selected: deck.selectedKey === keyName
        pressed: deck.isDown(keyName)
        onClicked: (mouse) => deck.click(keyName, mouse)
    }
}
