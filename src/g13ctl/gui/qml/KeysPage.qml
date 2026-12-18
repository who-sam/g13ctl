import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The deck and the binding editor. Side by side when that gives bigger keys,
// stacked (deck on top) on tall, narrow windows such as a half-screen tile.
Item {
    id: page
    clip: true
    property string selectedKey: "G1"
    property bool follow: true
    signal keyPicked(string key)
    signal followToggled(bool on)

    readonly property int editorW: Math.min(400, Math.max(330, width * 0.34))
    readonly property int legendH: 40
    readonly property int editorMinH: 300
    readonly property real uSide: Math.min((width - editorW - 16) / deck.gridW, (height - legendH) / deck.gridH)
    readonly property real uStack: Math.min(width / deck.gridW, (height - legendH - editorMinH - 16) / deck.gridH)
    readonly property bool stacked: uStack > uSide
    readonly property real deckH: stacked ? Math.max(0, uStack) * deck.gridH : height - legendH

    Item {
        id: deckArea
        x: 0
        y: 0
        width: page.stacked ? page.width : page.width - page.editorW - 16
        height: page.deckH + page.legendH

        DeckView {
            id: deck
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: page.deckH
            selectedKey: page.selectedKey
            onKeyPicked: (k) => page.keyPicked(k)
        }

        RowLayout {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: page.legendH
            spacing: 12
            Flow {
                Layout.fillWidth: true
                spacing: 12
                Repeater {
                    model: [["key", theme.blue], ["text", theme.green], ["cmd", theme.orange],
                            ["macro", theme.magenta], ["profile", theme.cyan], ["lcd", theme.yellow]]
                    delegate: Row {
                        required property var modelData
                        spacing: 5
                        Rectangle { width: 12; height: 3; radius: 1.5; color: parent.modelData[1]; anchors.verticalCenter: parent.verticalCenter }
                        Text {
                            text: backend.bindingTypes.filter(t => t.id === parent.modelData[0])[0].label
                            color: theme.dim
                            font.pixelSize: 11
                        }
                    }
                }
            }
            Switch {
                text: qsTr("Follow G13")
                checked: page.follow
                onToggled: page.followToggled(checked)
                ToolTip.visible: hovered
                ToolTip.delay: 500
                ToolTip.text: qsTr("Pressing a key on the G13 selects it here (Ctrl+F)")
            }
        }
    }

    BindingEditor {
        x: page.stacked ? 0 : page.width - page.editorW
        y: page.stacked ? deckArea.height + 12 : 0
        width: page.stacked ? page.width : page.editorW
        height: page.stacked ? page.height - y : page.height
        keyName: page.selectedKey
    }
}
