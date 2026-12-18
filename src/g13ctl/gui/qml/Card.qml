import QtQuick
import QtQuick.Layouts

// A titled panel. Children go into the column below the title.
Rectangle {
    id: card
    property string title: ""
    property string subtitle: ""
    default property alias content: body.data
    property alias headerExtra: extra.data
    property int padding: 18

    color: theme.surface
    radius: theme.radius
    border.color: theme.border
    border.width: 1
    implicitHeight: col.implicitHeight + padding * 2
    implicitWidth: 320

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: card.padding
        spacing: 14

        RowLayout {
            visible: card.title !== ""
            Layout.fillWidth: true
            spacing: 8
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    text: card.title
                    color: theme.foreground
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                Text {
                    visible: card.subtitle !== ""
                    text: card.subtitle
                    color: theme.dim
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
            Row { id: extra; spacing: 6; Layout.alignment: Qt.AlignTop }
        }

        ColumnLayout {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 12
        }
    }
}
