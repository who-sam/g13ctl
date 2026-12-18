import QtQuick
import QtQuick.Layouts

// Full-width notice that wraps instead of being cut off.
Rectangle {
    id: banner
    property color tone: theme.yellow
    property string text: ""
    Layout.fillWidth: true
    implicitHeight: label.implicitHeight + 18
    radius: theme.radius
    color: Qt.rgba(tone.r, tone.g, tone.b, 0.10)
    border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.6)

    Rectangle {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.margins: 1
        width: 3
        radius: 1.5
        color: banner.tone
    }
    Text {
        id: label
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 14
        anchors.rightMargin: 12
        wrapMode: Text.Wrap
        text: banner.text
        color: theme.foreground
        font.pixelSize: 12
        textFormat: Text.PlainText
    }
}
