import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Profiles as a strip of tabs: click edits, double-click makes it live on the G13.
Item {
    id: bar
    signal newProfile()
    implicitHeight: 38

    ListView {
        id: list
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        // as wide as the chips, so "+" sits right after them; scrolls when full
        width: Math.min(contentWidth, bar.width - addBtn.width - 6)
        height: 34
        orientation: ListView.Horizontal
        spacing: 6
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: backend.profileList
        currentIndex: backend.profileNames.indexOf(backend.editProfile)
        onCurrentIndexChanged: positionViewAtIndex(currentIndex, ListView.Contain)

        delegate: Rectangle {
            id: chip
            required property var modelData
            readonly property bool editing: modelData.name === backend.editProfile
            readonly property bool live: modelData.name === backend.activeProfile
            height: 34
            width: row.implicitWidth + 22
            radius: Math.min(theme.radius + 2, 10)
            color: editing ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                           : (ma.containsMouse ? Qt.rgba(theme.foreground.r, theme.foreground.g, theme.foreground.b, 0.06) : "transparent")
            border.width: 1
            border.color: editing ? theme.accent : theme.border

            RowLayout {
                id: row
                anchors.centerIn: parent
                spacing: 7
                Rectangle {
                    implicitWidth: 10; implicitHeight: 10; radius: 5
                    color: chip.modelData.color
                }
                Text {
                    text: chip.modelData.name
                    color: chip.editing ? theme.foreground : theme.text
                    font.pixelSize: 13
                    font.weight: chip.editing ? Font.DemiBold : Font.Normal
                }
                Text {
                    visible: chip.modelData.slot >= 0
                    text: "M" + (chip.modelData.slot + 1)
                    color: theme.dim
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                }
                Rectangle {
                    visible: chip.live
                    implicitWidth: 7; implicitHeight: 7; radius: 3.5
                    color: theme.green
                }
            }
            MouseArea {
                id: ma
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: backend.selectProfile(chip.modelData.name)
                onDoubleClicked: backend.activateProfile(chip.modelData.name)
            }
            ToolTip.visible: ma.containsMouse
            ToolTip.delay: 700
            ToolTip.text: (chip.live ? qsTr("Live on the G13") : qsTr("Double-click to make it live"))
                          + " · " + qsTr("%1 keys bound").arg(chip.modelData.bound)
        }
    }

    ToolButton {
        id: addBtn
        x: list.width + 6
        anchors.verticalCenter: parent.verticalCenter
        text: "+"
        font.pixelSize: 18
        onClicked: bar.newProfile()
        ToolTip.visible: hovered
        ToolTip.text: qsTr("New profile (Ctrl+N)")
    }
}
