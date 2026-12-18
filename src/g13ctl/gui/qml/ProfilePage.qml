import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Per-profile settings: backlight, thumbstick, bank & auto-switch, management.
ScrollView {
    id: page
    contentWidth: availableWidth
    clip: true
    readonly property var p: backend.profile

    GridLayout {
        width: page.availableWidth
        columns: page.availableWidth > 900 ? 2 : 1
        columnSpacing: 16
        rowSpacing: 16

        // ---------------- backlight
        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("Backlight")
            subtitle: qsTr("Keypad and LCD colour for “%1”").arg(page.p.name)

            ColorPicker {
                Layout.fillWidth: true
                color: page.p.color
                onPicked: (c) => backend.setProfileValue("color", c.toString())
            }
            FieldRow {
                label: qsTr("Brightness")
                RowLayout {
                    spacing: 8
                    Slider {
                        id: bright
                        implicitWidth: 200
                        from: 0; to: 100; stepSize: 5
                        value: page.p.brightness
                        onMoved: backend.setProfileValue("brightness", Math.round(value))
                    }
                    Text {
                        text: Math.round(bright.value) + "%"
                        color: theme.foreground
                        font.pixelSize: 12
                        Layout.preferredWidth: 36
                    }
                }
            }
        }

        // ---------------- thumbstick
        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("Thumbstick")
            subtitle: qsTr("One job per profile. LCD navigation: ▲▼ switch screens, ◄► move the highlight, click selects.")

            Segmented {
                Layout.fillWidth: true
                model: backend.stickModes
                current: page.p.stickMode
                onPicked: (id) => backend.setProfileValue("stickMode", id)
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 18
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    FieldRow {
                        label: qsTr("Deadzone")
                        hint: qsTr("Ignore drift near the centre")
                        RowLayout {
                            Slider {
                                id: dz
                                implicitWidth: 150
                                from: 0; to: 80; stepSize: 1
                                value: page.p.deadzone
                                onMoved: backend.setProfileValue("deadzone", Math.round(value))
                            }
                            Text { text: Math.round(dz.value) + "%"; color: theme.foreground; font.pixelSize: 12; Layout.preferredWidth: 34 }
                        }
                    }
                    FieldRow {
                        label: qsTr("Cursor speed")
                        enabled: page.p.stickMode === "mouse"
                        opacity: enabled ? 1 : 0.45
                        RowLayout {
                            Slider {
                                id: spd
                                implicitWidth: 150
                                from: 0.2; to: 4.0; stepSize: 0.1
                                value: page.p.speed
                                onMoved: backend.setProfileValue("speed", value)
                            }
                            Text { text: spd.value.toFixed(1) + "×"; color: theme.foreground; font.pixelSize: 12; Layout.preferredWidth: 34 }
                        }
                    }
                    FieldRow {
                        label: qsTr("Acceleration")
                        enabled: page.p.stickMode === "mouse"
                        opacity: enabled ? 1 : 0.45
                        RowLayout {
                            Slider {
                                id: acc
                                implicitWidth: 150
                                from: 1.0; to: 3.0; stepSize: 0.1
                                value: page.p.accel
                                onMoved: backend.setProfileValue("accel", value)
                            }
                            Text { text: acc.value.toFixed(1); color: theme.foreground; font.pixelSize: 12; Layout.preferredWidth: 34 }
                        }
                    }
                }
                ColumnLayout {
                    spacing: 6
                    StickPad {
                        Layout.preferredWidth: 110
                        Layout.preferredHeight: 110
                        stickX: backend.stickX
                        stickY: backend.stickY
                        deadzone: dz.value
                        showLabel: false
                        pressed: backend.pressedKeys.indexOf("STICK_PRESS") >= 0
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: backend.connected ? qsTr("live") : qsTr("no device")
                        color: theme.dim
                        font.pixelSize: 11
                    }
                }
            }
        }

        // ---------------- bank & switching
        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("When this profile is used")

            FieldRow {
                label: qsTr("M-key")
                hint: qsTr("Physical bank key that activates it")
                Segmented {
                    model: [{ id: "0", label: "M1" }, { id: "1", label: "M2" }, { id: "2", label: "M3" }, { id: "-1", label: qsTr("None") }]
                    current: String(page.p.slot)
                    onPicked: (id) => backend.setProfileValue("slot", parseInt(id))
                }
            }
            FieldRow {
                label: qsTr("Start with this profile")
                hint: page.p.isDefault ? qsTr("This is the default profile") : qsTr("Used when g13ctld starts")
                Switch {
                    checked: page.p.isDefault
                    enabled: !page.p.isDefault
                    onToggled: backend.setProfileValue("isDefault", checked)
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Text { text: qsTr("Switch automatically for windows"); color: theme.foreground; font.pixelSize: 13 }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: qsTr("Hyprland window class patterns, comma separated. Prefix with title: to match the title.")
                    color: theme.dim
                    font.pixelSize: 11
                }
                TextField {
                    id: matchField
                    Layout.fillWidth: true
                    placeholderText: qsTr("steam_app_.*, cs2, title:Blender")
                    text: page.p.match
                    font.family: "monospace"
                    onEditingFinished: if (text !== page.p.match) backend.setProfileValue("match", text)
                }
            }
        }

        // ---------------- manage
        Card {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            title: qsTr("Profile")

            FieldRow {
                label: qsTr("Name")
                RowLayout {
                    TextField {
                        id: nameField
                        implicitWidth: 180
                        text: page.p.name
                        onAccepted: {
                            var err = backend.renameProfile(text)
                            nameErr.text = err
                            if (err !== "") text = page.p.name
                        }
                    }
                }
            }
            Text {
                id: nameErr
                visible: text !== ""
                color: theme.red
                font.pixelSize: 12
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                AccentButton {
                    text: page.p.name === backend.activeProfile ? qsTr("Active on G13") : qsTr("Activate now")
                    enabled: page.p.name !== backend.activeProfile
                    onClicked: backend.activateProfile(page.p.name)
                }
                Item { Layout.fillWidth: true }
                Button {
                    text: qsTr("Delete…")
                    flat: true
                    enabled: backend.profileNames.length > 1
                    onClicked: confirmDelete.open()
                }
            }
        }
    }

    Dialog {
        id: confirmDelete
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        title: qsTr("Delete “%1”?").arg(page.p.name)
        standardButtons: Dialog.Cancel | Dialog.Ok
        Text {
            text: qsTr("Its key bindings are removed from config.toml.")
            color: theme.foreground
        }
        onAccepted: backend.deleteProfile()
    }
}
