import QtQuick
import QtQuick.Layouts

// One-of-N selector. model: [{id, label}] ; current: id
Rectangle {
    id: seg
    property var model: []
    property string current: ""
    signal picked(string id)

    implicitHeight: 32
    implicitWidth: row.implicitWidth + 6
    radius: Math.min(8, theme.radius + 2)
    color: theme.surfaceAlt
    border.color: theme.border
    opacity: enabled ? 1 : 0.5

    RowLayout {
        id: row
        anchors.fill: parent
        anchors.margins: 3
        spacing: 2
        Repeater {
            model: seg.model
            delegate: Rectangle {
                required property var modelData
                readonly property bool on: modelData.id === seg.current
                Layout.fillHeight: true
                Layout.fillWidth: true
                implicitWidth: t.implicitWidth + 20
                radius: Math.max(2, seg.radius - 3)
                color: on ? theme.accent : (ma.containsMouse ? Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0.06) : "transparent")
                Text {
                    id: t
                    anchors.centerIn: parent
                    text: modelData.label
                    font.pixelSize: 12
                    font.weight: parent.on ? Font.DemiBold : Font.Normal
                    color: parent.on ? theme.accentForeground : theme.foreground
                }
                MouseArea {
                    id: ma
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: if (seg.enabled) seg.picked(parent.modelData.id)
                }
            }
        }
    }
}
