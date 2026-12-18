import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import G13 1.0

// Large live LCD with the same controls the thumbstick gives on the device.
ScrollView {
    id: page
    contentWidth: availableWidth
    clip: true

    ColumnLayout {
        width: page.availableWidth
        spacing: 16

        Card {
            Layout.fillWidth: true
            title: qsTr("Live display")
            subtitle: backend.online ? qsTr("Mirrors the G13's 160×43 LCD")
                                     : qsTr("Preview only — g13ctld is not running, so nothing reaches the device")

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(360, width * 43 / 160 + 28)
                radius: Math.min(theme.radius + 4, 14)
                color: theme.light ? "#2a2c31" : "#0c0d10"
                border.color: theme.border
                LcdView {
                    anchors.fill: parent
                    anchors.margins: 14
                    frame: backend.frame
                    tint: backend.profile.color
                    backgroundColor: parent.color
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    // in ▲ ▼ order, the ones outside the rotation last
                    model: {
                        const rot = backend.general.screens
                        const all = backend.screens
                        return all.filter(s => rot.indexOf(s.id) >= 0)
                                  .sort((a, b) => rot.indexOf(a.id) - rot.indexOf(b.id))
                                  .concat(all.filter(s => rot.indexOf(s.id) < 0))
                    }
                    delegate: Chip {
                        required property var modelData
                        text: modelData.label
                        checked: backend.liveScreen === modelData.id
                        onClicked: backend.showScreen(modelData.id)
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 18

                // D-pad: same grammar as the stick in LCD mode
                GridLayout {
                    columns: 3
                    rowSpacing: 4
                    columnSpacing: 4
                    Item { implicitWidth: 1; implicitHeight: 1 }
                    Button { text: "▲"; implicitWidth: 48; onClicked: backend.nav("up"); ToolTip.visible: hovered; ToolTip.text: qsTr("Previous screen (↑)") }
                    Item { implicitWidth: 1; implicitHeight: 1 }
                    Button { text: "◀"; implicitWidth: 48; onClicked: backend.nav("left"); ToolTip.visible: hovered; ToolTip.text: qsTr("Move highlight (←)") }
                    Button { text: "●"; implicitWidth: 48; highlighted: true; onClicked: backend.nav("click"); ToolTip.visible: hovered; ToolTip.text: qsTr("Select (Enter)") }
                    Button { text: "▶"; implicitWidth: 48; onClicked: backend.nav("right"); ToolTip.visible: hovered; ToolTip.text: qsTr("Move highlight (→)") }
                    Item { implicitWidth: 1; implicitHeight: 1 }
                    Button { text: "▼"; implicitWidth: 48; onClicked: backend.nav("down"); ToolTip.visible: hovered; ToolTip.text: qsTr("Next screen (↓)") }
                    Item { implicitWidth: 1; implicitHeight: 1 }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: theme.dim
                        font.pixelSize: 12
                        text: qsTr("▲ ▼ switch screens · ◀ ▶ move the highlight · ● selects. Arrow keys and Enter work here too.")
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Chip { text: qsTr("Dismiss alert"); onClicked: backend.dismiss() }
                        Chip { text: qsTr("Test notification"); onClicked: backend.testNotification(false) }
                        Chip { text: qsTr("Arabic test"); onClicked: backend.testNotification(true) }
                    }
                }
            }
        }

        Card {
            Layout.fillWidth: true
            title: qsTr("Pomodoro")
            subtitle: qsTr("Keeps counting while other screens are shown")
            Flow {
                Layout.fillWidth: true
                spacing: 6
                Chip { text: qsTr("Start / pause"); tone: theme.green; checked: true; onClicked: backend.pomodoro("toggle") }
                Chip { text: qsTr("Reset"); onClicked: backend.pomodoro("reset") }
                Chip { text: qsTr("Skip phase"); onClicked: backend.pomodoro("skip") }
                Chip { text: "−5"; onClicked: backend.pomodoro("-5") }
                Chip { text: "+5"; onClicked: backend.pomodoro("+5") }
                Repeater {
                    model: [15, 25, 30, 45, 60]
                    delegate: Chip {
                        required property int modelData
                        text: modelData + "m"
                        onClicked: backend.pomodoro("set:" + modelData)
                    }
                }
            }
        }

        Shortcut { sequence: "Up"; enabled: page.visible; onActivated: backend.nav("up") }
        Shortcut { sequence: "Down"; enabled: page.visible; onActivated: backend.nav("down") }
        Shortcut { sequence: "Left"; enabled: page.visible; onActivated: backend.nav("left") }
        Shortcut { sequence: "Right"; enabled: page.visible; onActivated: backend.nav("right") }
        Shortcut { sequences: ["Return", "Enter"]; enabled: page.visible; onActivated: backend.nav("click") }
    }
}
