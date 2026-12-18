import QtQuick
import QtQuick.Layouts

// "Label + hint" on the left, a control on the right.
RowLayout {
    id: row
    property string label: ""
    property string hint: ""
    default property alias control: slot.data
    Layout.fillWidth: true
    spacing: 16

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 2
        Text {
            text: row.label
            color: theme.foreground
            font.pixelSize: 13
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }
        Text {
            visible: row.hint !== ""
            text: row.hint
            color: theme.dim
            font.pixelSize: 11
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }
    }
    Item {
        id: slot
        Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
        implicitWidth: childrenRect.width
        implicitHeight: childrenRect.height
    }
}
