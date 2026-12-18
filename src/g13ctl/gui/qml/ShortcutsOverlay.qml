import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: pop
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 24
    width: 440

    readonly property var rows: [
        ["Ctrl+1 … Ctrl+4", qsTr("Keys · Profile · LCD · Settings")],
        ["Ctrl+N", qsTr("New profile (copy of the current one)")],
        ["Ctrl+PgUp / PgDn", qsTr("Previous / next profile")],
        ["Ctrl+Enter", qsTr("Activate the profile being edited")],
        ["Ctrl+F", qsTr("Follow G13 key presses on/off")],
        ["Delete", qsTr("Clear the selected key (Keys page)")],
        ["↑ ↓ ← → Enter", qsTr("Drive the LCD (LCD page)")],
        ["F1  /  ?", qsTr("This help")],
        ["Ctrl+Q", qsTr("Quit")]
    ]

    background: Rectangle {
        color: theme.surface
        radius: theme.radius
        border.color: theme.border
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        Text {
            text: qsTr("Keyboard shortcuts")
            color: theme.foreground
            font.pixelSize: 16
            font.weight: Font.DemiBold
        }
        GridLayout {
            columns: 2
            columnSpacing: 18
            rowSpacing: 8
            Repeater {
                model: pop.rows.length * 2
                delegate: Text {
                    required property int index
                    readonly property var r: pop.rows[Math.floor(index / 2)]
                    text: index % 2 === 0 ? r[0] : r[1]
                    color: index % 2 === 0 ? theme.accent : theme.foreground
                    font.family: index % 2 === 0 ? "monospace" : ""
                    font.pixelSize: 12
                }
            }
        }
    }
}
