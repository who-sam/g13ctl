import QtQuick

// Small selectable pill button.
Rectangle {
    id: chip
    property string text: ""
    property bool checked: false
    property color tone: theme.accent
    signal clicked()

    implicitHeight: 28
    implicitWidth: label.implicitWidth + 22
    radius: Math.min(14, Math.max(4, theme.radius + 2))
    opacity: enabled ? 1 : 0.45
    color: checked ? Qt.rgba(tone.r, tone.g, tone.b, 0.18)
                   : (mouse.containsMouse ? Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0.07) : "transparent")
    border.width: 1
    border.color: checked ? tone : theme.border

    Text {
        id: label
        anchors.centerIn: parent
        text: chip.text
        color: chip.checked ? chip.tone : theme.foreground
        font.pixelSize: 12
        font.weight: chip.checked ? Font.DemiBold : Font.Normal
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: chip.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (chip.enabled) chip.clicked()
    }
}
