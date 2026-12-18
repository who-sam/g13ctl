import QtQuick
import QtQuick.Controls

// One physical key on the deck.
Rectangle {
    id: cap
    property string keyName: ""
    property string caption: keyName      // printed on the cap
    property string label: ""             // binding summary
    property string kind: "none"          // binding type, picks the accent stripe
    property bool selected: false
    property bool pressed: false
    property bool reserved: false
    property bool forceCompact: false
    property real round: Math.min(theme.radius + 2, 10)
    signal clicked(var mouse)

    readonly property color kindColor: ({
        key: theme.blue, text: theme.green, cmd: theme.orange, macro: theme.magenta,
        profile: theme.cyan, lcd: theme.yellow
    })[kind] || theme.border

    radius: round
    color: pressed ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.35)
                   : (hover.containsMouse ? Qt.lighter(theme.surface, theme.light ? 0.97 : 1.18) : theme.surface)
    border.width: selected ? 2 : 1
    border.color: selected ? theme.accent : (pressed ? theme.accent : theme.border)
    Behavior on color { ColorAnimation { duration: 90 } }

    Text {
        id: nameText
        anchors.left: parent.left
        anchors.leftMargin: Math.max(4, Math.min(7, cap.width * 0.08))
        y: cap.compact ? (cap.height - height) / 2 : Math.max(2, Math.min(5, cap.height * 0.08))
        text: cap.caption
        color: cap.selected ? theme.accent : theme.dim
        font.pixelSize: Math.max(10, Math.min(13, Math.round(cap.height * 0.2)))
        font.weight: Font.DemiBold
    }

    // Tall caps: name in the corner, binding centred. Short caps (L-keys):
    // both on one line.
    readonly property bool compact: forceCompact
    Text {
        anchors.left: cap.compact ? nameText.right : parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: cap.compact ? 0 : Math.round(cap.height * 0.09)
        anchors.leftMargin: 6
        anchors.rightMargin: 6
        text: cap.reserved ? "" : (cap.label !== "" ? cap.label : "·")
        color: cap.label !== "" ? theme.foreground : theme.border
        horizontalAlignment: cap.compact ? Text.AlignRight : Text.AlignHCenter
        elide: Text.ElideRight
        maximumLineCount: cap.compact ? 1 : 2
        wrapMode: cap.compact ? Text.NoWrap : Text.WordWrap
        // a single long word ("Pomodoro") shrinks instead of breaking mid-word
        fontSizeMode: Text.Fit
        minimumPixelSize: 9
        height: cap.compact ? cap.height : cap.height * 0.56
        verticalAlignment: Text.AlignVCenter
        font.pixelSize: Math.max(11, Math.min(15, Math.round(cap.height * 0.24)))
    }

    Rectangle {
        visible: cap.kind !== "none" && !cap.reserved
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottomMargin: 4
        width: parent.width * 0.42
        height: 3
        radius: 1.5
        color: cap.kindColor
    }

    MouseArea {
        id: hover
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        cursorShape: Qt.PointingHandCursor
        onClicked: (mouse) => cap.clicked(mouse)
    }

    ToolTip.visible: hover.containsMouse && cap.label.length > 10
    ToolTip.delay: 500
    ToolTip.text: cap.label
}
