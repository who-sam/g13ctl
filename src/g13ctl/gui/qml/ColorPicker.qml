import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Hue strip + saturation/value square + hex field + swatches.
ColumnLayout {
    id: picker
    property color color: "#5aff6e"
    signal picked(color c)
    spacing: 12

    property real h: 0
    property real s: 1
    property real v: 1
    property bool internal: false

    function fromColor() {
        if (internal) return
        var hh = picker.color.hsvHue
        if (hh >= 0) h = hh
        s = picker.color.hsvSaturation
        v = picker.color.hsvValue
    }
    onColorChanged: fromColor()
    Component.onCompleted: fromColor()

    function emitHsv() {
        internal = true
        picker.picked(Qt.hsva(h, s, v, 1))
        internal = false
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 12

        Rectangle {
            id: sv
            Layout.fillWidth: true
            Layout.preferredHeight: 130
            radius: Math.min(theme.radius, 6)
            clip: true
            color: Qt.hsva(picker.h, 1, 1, 1)
            Rectangle {
                anchors.fill: parent
                radius: parent.radius
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: "#ffffffff" }
                    GradientStop { position: 1; color: "#00ffffff" }
                }
            }
            Rectangle {
                anchors.fill: parent
                radius: parent.radius
                gradient: Gradient {
                    GradientStop { position: 0; color: "#00000000" }
                    GradientStop { position: 1; color: "#ff000000" }
                }
            }
            Rectangle {
                width: 14; height: 14; radius: 7
                x: picker.s * sv.width - 7
                y: (1 - picker.v) * sv.height - 7
                color: "transparent"
                border.color: picker.v > 0.5 ? "black" : "white"
                border.width: 2
            }
            MouseArea {
                anchors.fill: parent
                preventStealing: true
                function pick(mx, my) {
                    picker.s = Math.max(0, Math.min(1, mx / width))
                    picker.v = Math.max(0, Math.min(1, 1 - my / height))
                    picker.emitHsv()
                }
                onPressed: (m) => pick(m.x, m.y)
                onPositionChanged: (m) => pick(m.x, m.y)
            }
        }

        Rectangle {
            id: hue
            Layout.preferredWidth: 18
            Layout.preferredHeight: 130
            radius: Math.min(theme.radius, 6)
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#ff0000" }
                GradientStop { position: 0.167; color: "#ffff00" }
                GradientStop { position: 0.333; color: "#00ff00" }
                GradientStop { position: 0.5; color: "#00ffff" }
                GradientStop { position: 0.667; color: "#0000ff" }
                GradientStop { position: 0.833; color: "#ff00ff" }
                GradientStop { position: 1.0; color: "#ff0000" }
            }
            Rectangle {
                x: -3; width: parent.width + 6; height: 4; radius: 2
                y: picker.h * hue.height - 2
                color: "white"; border.color: "black"
            }
            MouseArea {
                anchors.fill: parent
                preventStealing: true
                function pick(my) { picker.h = Math.max(0, Math.min(0.999, my / height)); picker.emitHsv() }
                onPressed: (m) => pick(m.y)
                onPositionChanged: (m) => pick(m.y)
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Repeater {
            model: backend.colorPresets
            delegate: Rectangle {
                required property string modelData
                width: 24; height: 24; radius: 12
                color: modelData
                border.width: Qt.colorEqual(picker.color, modelData) ? 2 : 1
                border.color: Qt.colorEqual(picker.color, modelData) ? theme.foreground : theme.border
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: picker.picked(parent.modelData)
                }
            }
        }
        Item { Layout.fillWidth: true }
        TextField {
            id: hex
            Layout.preferredWidth: 96
            font.family: "monospace"
            text: picker.color.toString().toUpperCase()
            validator: RegularExpressionValidator { regularExpression: /#?[0-9A-Fa-f]{6}/ }
            onEditingFinished: {
                var t = text.startsWith("#") ? text : "#" + text
                if (t.length === 7) picker.picked(t)
            }
        }
    }
}
