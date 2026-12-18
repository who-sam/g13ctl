import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Daemon / device state, with a Start button while the service is stopped.
Rectangle {
    id: pill
    property bool compact: false
    readonly property color dot: !backend.checked ? theme.dim
                               : !backend.online ? theme.red
                               : backend.connected ? theme.green : theme.yellow
    readonly property string label: !backend.checked ? qsTr("Checking…")
                                  : !backend.online ? qsTr("Service stopped")
                                  : backend.connected ? qsTr("G13 connected") : qsTr("G13 not plugged in")
    implicitHeight: 34
    implicitWidth: row.implicitWidth + 20
    radius: 17
    color: Qt.rgba(dot.r, dot.g, dot.b, 0.10)
    border.color: Qt.rgba(dot.r, dot.g, dot.b, 0.45)

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: 8
        Rectangle { implicitWidth: 8; implicitHeight: 8; radius: 4; color: pill.dot }
        Text {
            visible: !pill.compact || !backend.online
            text: pill.label
            color: theme.foreground
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
        Text {
            visible: backend.checked && !backend.online
            text: backend.starting ? qsTr("starting…") : qsTr("Start")
            color: theme.accent
            font.pixelSize: 12
            font.weight: Font.Bold
            font.underline: startMa.containsMouse
            MouseArea {
                id: startMa
                anchors.fill: parent
                anchors.margins: -6
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                enabled: !backend.starting
                onClicked: backend.startDaemon()
            }
        }
    }
    HoverHandler { id: hover }
    ToolTip.visible: hover.hovered && backend.checked
    ToolTip.delay: 400
    ToolTip.text: !backend.online ? qsTr("g13ctld is not running. Edits are saved and apply when it starts.")
                 : backend.connected ? (backend.autoSwitched ? qsTr("Profile picked by a window rule") : qsTr("Changes apply instantly"))
                 : qsTr("g13ctld is running. Plug in the G13 — it is picked up automatically.")
}
