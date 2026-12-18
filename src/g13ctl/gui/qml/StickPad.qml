import QtQuick

// Live thumbstick position with the deadzone drawn as a ring.
Item {
    id: pad
    property real stickX: 0
    property real stickY: 0
    property real deadzone: 20     // percent
    property bool selected: false
    property bool pressed: false
    property bool showLabel: true
    signal clicked()

    Rectangle {
        id: well
        anchors.fill: parent
        radius: width / 2
        color: theme.surfaceAlt
        border.width: pad.selected ? 2 : 1
        border.color: pad.selected ? theme.accent : theme.border

        Rectangle {
            anchors.centerIn: parent
            width: parent.width * pad.deadzone / 100
            height: width
            radius: width / 2
            color: "transparent"
            border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.4)
            border.width: 1
            visible: pad.deadzone > 0
        }
        Rectangle { anchors.centerIn: parent; width: parent.width - 2; height: 1; color: theme.border; opacity: 0.6 }
        Rectangle { anchors.centerIn: parent; width: 1; height: parent.height - 2; color: theme.border; opacity: 0.6 }

        Rectangle {
            id: knob
            width: parent.width * 0.42
            height: width
            radius: width / 2
            x: (parent.width - width) / 2 + pad.stickX * (parent.width - width) / 2
            y: (parent.height - height) / 2 + pad.stickY * (parent.height - height) / 2
            color: pad.pressed ? theme.accent : Qt.lighter(theme.surface, theme.light ? 0.92 : 1.35)
            border.color: theme.border
            Behavior on x { NumberAnimation { duration: 40 } }
            Behavior on y { NumberAnimation { duration: 40 } }
            Text {
                visible: pad.showLabel
                anchors.centerIn: parent
                text: "PRESS"
                font.pixelSize: Math.max(8, parent.width * 0.17)
                font.weight: Font.DemiBold
                color: pad.pressed ? theme.accentForeground : theme.dim
            }
        }
    }
    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: pad.clicked()
    }
}
