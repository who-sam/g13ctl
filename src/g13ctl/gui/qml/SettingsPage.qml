import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Settings shared by every profile.
ScrollView {
    id: page
    contentWidth: availableWidth
    clip: true
    readonly property var g: backend.general

    function idx(list, id) {
        for (let i = 0; i < list.length; i++) if (list[i].id === id) return i
        return 0
    }
    function screenLabel(id) {
        return backend.screens[idx(backend.screens, id)].label
    }
    readonly property var hiddenScreens: backend.screens.filter(s => page.g.screens.indexOf(s.id) < 0)

    GridLayout {
        width: page.availableWidth
        columns: page.availableWidth > 900 ? 2 : 1
        columnSpacing: 16
        rowSpacing: 16

        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("LCD")

            FieldRow {
                label: qsTr("Startup screen")
                ComboBox {
                    implicitWidth: 170
                    model: backend.screens
                    textRole: "label"
                    currentIndex: page.idx(backend.screens, page.g.lcdScreen)
                    onActivated: (i) => backend.setGeneral("lcdScreen", backend.screens[i].id)
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text { text: qsTr("Screens visited with ▲ ▼, in this order"); color: theme.foreground; font.pixelSize: 13 }
                Repeater {
                    model: page.g.screens
                    delegate: Rectangle {
                        id: row
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        implicitHeight: 34
                        radius: Math.min(4, theme.radius)
                        color: rowHover.hovered ? theme.surfaceAlt : "transparent"
                        HoverHandler { id: rowHover }
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            spacing: 2
                            Text {
                                text: (row.index + 1) + "."
                                color: theme.dim
                                font.pixelSize: 12
                                Layout.preferredWidth: 20
                            }
                            Text {
                                text: page.screenLabel(row.modelData)
                                color: theme.foreground
                                font.pixelSize: 13
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            ToolButton {
                                text: "▲"
                                enabled: row.index > 0
                                implicitWidth: 34
                                onClicked: backend.moveScreen(row.modelData, -1)
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Move earlier")
                            }
                            ToolButton {
                                text: "▼"
                                enabled: row.index < page.g.screens.length - 1
                                implicitWidth: 34
                                onClicked: backend.moveScreen(row.modelData, 1)
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Move later")
                            }
                            ToolButton {
                                text: "✕"
                                enabled: page.g.screens.length > 1
                                implicitWidth: 34
                                onClicked: backend.setScreenInRotation(row.modelData, false)
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Skip this screen with ▲ ▼")
                            }
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    visible: page.hiddenScreens.length > 0
                    spacing: 6
                    Text { text: qsTr("Not in rotation:"); color: theme.dim; font.pixelSize: 12; height: 30; verticalAlignment: Text.AlignVCenter }
                    Repeater {
                        model: page.hiddenScreens
                        delegate: Chip {
                            required property var modelData
                            text: "+ " + modelData.label
                            onClicked: backend.setScreenInRotation(modelData.id, true)
                        }
                    }
                }
            }
            FieldRow {
                label: qsTr("12-hour clock")
                Switch { checked: page.g.clock12h; onToggled: backend.setGeneral("clock12h", checked) }
            }
            FieldRow {
                label: qsTr("Inverted display")
                hint: qsTr("Lit background, dark text")
                Switch { checked: page.g.lcdInvert; onToggled: backend.setGeneral("lcdInvert", checked) }
            }
            FieldRow {
                label: qsTr("Screensaver")
                ComboBox {
                    implicitWidth: 200
                    model: backend.effects
                    textRole: "label"
                    currentIndex: page.idx(backend.effects, page.g.effect)
                    onActivated: (i) => backend.setGeneral("effect", backend.effects[i].id)
                }
            }
            FieldRow {
                label: qsTr("Prayer times city")
                ComboBox {
                    implicitWidth: 170
                    model: backend.cities
                    currentIndex: Math.max(0, backend.cities.indexOf(page.g.city))
                    onActivated: (i) => backend.setGeneral("city", backend.cities[i])
                }
            }
        }

        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("Desktop notifications")
            subtitle: qsTr("Shown on the LCD as they arrive; your normal notification daemon keeps working.")

            FieldRow {
                label: qsTr("Show on the LCD")
                Switch { checked: page.g.notifyEnabled; onToggled: backend.setGeneral("notifyEnabled", checked) }
            }
            FieldRow {
                label: qsTr("Show for")
                enabled: page.g.notifyEnabled
                opacity: enabled ? 1 : 0.45
                RowLayout {
                    SpinBox {
                        from: 1; to: 120
                        value: page.g.notifyTimeout
                        editable: true
                        onValueModified: backend.setGeneral("notifyTimeout", value)
                    }
                    Text { text: qsTr("s"); color: theme.dim }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                enabled: page.g.notifyEnabled
                opacity: enabled ? 1 : 0.45
                spacing: 4
                Text { text: qsTr("Ignore these apps"); color: theme.foreground; font.pixelSize: 13 }
                TextField {
                    Layout.fillWidth: true
                    placeholderText: qsTr("Spotify, Slack")
                    text: page.g.ignoreApps
                    onEditingFinished: if (text !== page.g.ignoreApps) backend.setGeneral("ignoreApps", text)
                }
            }
        }

        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("Macro recorder")
            subtitle: qsTr("Press MR, then a G-key, type the macro, and press MR again.")
            FieldRow {
                label: qsTr("Record keys from")
                hint: page.g.recordSource === "all_keyboards" ? qsTr("Needs read access to your keyboards (see README)") : ""
                Segmented {
                    model: [{ id: "g13", label: qsTr("G13 only") }, { id: "all_keyboards", label: qsTr("All keyboards") }]
                    current: page.g.recordSource
                    onPicked: (id) => backend.setGeneral("recordSource", id)
                }
            }
        }

        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("Service")

            FieldRow {
                label: backend.online ? (backend.connected ? qsTr("g13ctld is running, G13 connected")
                                                           : qsTr("g13ctld is running, waiting for the G13"))
                                      : qsTr("g13ctld is not running")
                hint: qsTr("Logs: journalctl --user -u g13ctld -f")
                AccentButton {
                    text: backend.online ? qsTr("Restart") : (backend.starting ? qsTr("Starting…") : qsTr("Start"))
                    enabled: !backend.starting
                    onClicked: backend.startDaemon()
                }
            }
            FieldRow {
                label: qsTr("Configuration file")
                hint: backend.configPath
                Button {
                    text: qsTr("Reload")
                    flat: true
                    enabled: backend.online
                    onClicked: backend.reloadDaemon()
                }
            }
            Repeater {
                model: backend.warnings
                delegate: Text {
                    required property string modelData
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "⚠ " + modelData
                    color: theme.yellow
                    font.pixelSize: 12
                }
            }
        }
    }
}
