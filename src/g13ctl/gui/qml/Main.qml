import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1280
    height: 820
    // Hyprland tiles windows to whatever size it likes; the layout adapts
    // instead of relying on a minimum size the compositor may ignore.
    minimumWidth: 520
    minimumHeight: 480
    visible: true
    title: qsTr("G13 Studio")
    color: theme.background

    Material.theme: theme.light ? Material.Light : Material.Dark
    Material.accent: theme.accent
    Material.primary: theme.accent
    Material.background: theme.surface
    Material.foreground: theme.foreground

    property int page: Math.max(0, Math.min(3, startPage))
    property string selectedKey: "G1"
    property bool follow: true
    readonly property bool narrow: width < 900

    readonly property var pages: [qsTr("Keys"), qsTr("Profile"), qsTr("LCD"), qsTr("Settings")]

    function cycleProfile(delta) {
        var names = backend.profileNames
        var i = names.indexOf(backend.editProfile)
        backend.selectProfile(names[(i + delta + names.length) % names.length])
    }

    Connections {
        target: backend
        function onKeyPressedOnDevice(k) {
            if (win.follow && /^(G\d+|L\d|STICK_)/.test(k)) {
                win.selectedKey = k
                win.page = 0
                if (backend.activeProfile !== backend.editProfile) backend.selectProfile(backend.activeProfile)
            }
        }
        function onToast(msg, isError) { toast.show(msg, isError) }
    }

    // ---- shortcuts
    Shortcut { sequence: "Ctrl+1"; onActivated: win.page = 0 }
    Shortcut { sequence: "Ctrl+2"; onActivated: win.page = 1 }
    Shortcut { sequence: "Ctrl+3"; onActivated: win.page = 2 }
    Shortcut { sequence: "Ctrl+4"; onActivated: win.page = 3 }
    Shortcut { sequence: "Ctrl+N"; onActivated: newProfileDialog.open() }
    Shortcut { sequence: "Ctrl+PgDown"; onActivated: win.cycleProfile(1) }
    Shortcut { sequence: "Ctrl+PgUp"; onActivated: win.cycleProfile(-1) }
    Shortcut { sequences: ["Ctrl+Return", "Ctrl+Enter"]; onActivated: backend.activateProfile(backend.editProfile) }
    Shortcut { sequence: "Ctrl+F"; onActivated: win.follow = !win.follow }
    Shortcut { sequence: "Ctrl+Q"; onActivated: Qt.quit() }
    Shortcut { sequences: ["F1", "?"]; onActivated: help.open() }
    Shortcut { sequence: "Delete"; enabled: win.page === 0; onActivated: backend.clearBinding(win.selectedKey) }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ---- top bar: app, profiles, status
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 58
            color: theme.surfaceAlt
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: theme.border }

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: 10
                spacing: 12

                Image {
                    source: appIcon
                    sourceSize.width: 30
                    sourceSize.height: 30
                    Layout.preferredWidth: 30
                    Layout.preferredHeight: 30
                }
                Text {
                    visible: !win.narrow
                    text: qsTr("G13 Studio")
                    color: theme.foreground
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }
                Rectangle { implicitWidth: 1; implicitHeight: 24; color: theme.border; visible: !win.narrow }

                ProfileBar {
                    Layout.fillWidth: true
                    onNewProfile: newProfileDialog.open()
                }

                StatusPill { compact: win.narrow }
                ToolButton {
                    text: "?"
                    font.pixelSize: 15
                    onClicked: help.open()
                    ToolTip.visible: hovered
                    ToolTip.text: qsTr("Keyboard shortcuts (F1)")
                }
            }
        }

        // ---- page tabs + what is being edited
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            Layout.topMargin: 6
            spacing: 4

            Repeater {
                model: win.pages
                delegate: Item {
                    id: tab
                    required property string modelData
                    required property int index
                    readonly property bool on: win.page === index
                    implicitWidth: tabText.implicitWidth + 28
                    implicitHeight: 42
                    Text {
                        id: tabText
                        anchors.centerIn: parent
                        text: tab.modelData
                        color: tab.on ? theme.foreground : theme.dim
                        font.pixelSize: 14
                        font.weight: tab.on ? Font.DemiBold : Font.Normal
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: parent.width - 16
                        height: 2
                        radius: 1
                        color: theme.accent
                        visible: tab.on
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: win.page = tab.index
                    }
                }
            }
            Item { Layout.fillWidth: true }
            Rectangle {
                implicitWidth: 9; implicitHeight: 9; radius: 4.5
                color: backend.profile.color
            }
            Text {
                Layout.maximumWidth: win.width * 0.4
                elide: Text.ElideRight
                text: backend.editProfile === backend.activeProfile
                      ? qsTr("%1 · live on the G13").arg(backend.profile.name)
                      : qsTr("Editing %1 · %2 is live").arg(backend.profile.name).arg(backend.activeProfile)
                color: theme.dim
                font.pixelSize: 12
            }
            Button {
                visible: backend.editProfile !== backend.activeProfile
                text: qsTr("Make live")
                flat: true
                onClicked: backend.activateProfile(backend.editProfile)
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }

        // ---- banners
        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            Layout.topMargin: 10
            spacing: 8
            visible: errBanner.shown || warnBanner.shown

            Banner {
                id: errBanner
                tone: theme.red
                readonly property bool shown: backend.loadError !== ""
                visible: shown
                text: qsTr("config.toml has an error and was not loaded: %1. Saving from here replaces it.").arg(backend.loadError)
            }
            Banner {
                id: warnBanner
                tone: theme.yellow
                readonly property string problem: backend.outputProblem
                readonly property bool shown: backend.daemonConfigError !== "" || problem !== ""
                visible: shown
                text: backend.daemonConfigError !== ""
                      ? qsTr("g13ctld could not read config.toml and runs on defaults: %1").arg(backend.daemonConfigError)
                      : problem === "no_evdev"
                        ? qsTr("python-evdev is missing, so the G13's keys and stick do nothing. Run: sudo ./scripts/setup-system.sh && systemctl --user restart g13ctld")
                      : problem === "uinput_denied"
                        ? qsTr("g13ctld may not write to /dev/uinput, so G-keys send nothing. Run sudo ./scripts/setup-system.sh, then log out and back in.")
                      : problem === "dry_run"
                        ? qsTr("g13ctld runs with --dry-run: key presses are not sent to the desktop.")
                        : qsTr("Key output is off: %1").arg(problem)
            }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: 16
            currentIndex: win.page

            KeysPage {
                selectedKey: win.selectedKey
                follow: win.follow
                onKeyPicked: (k) => win.selectedKey = k
                onFollowToggled: (on) => win.follow = on
            }
            ProfilePage {}
            LcdPage {}
            SettingsPage {}
        }
    }

    // ---- new profile dialog
    Dialog {
        id: newProfileDialog
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        title: qsTr("New profile")
        standardButtons: Dialog.Cancel | Dialog.Ok
        readonly property string problem: {
            var n = nameField.text.trim()
            if (n === "") return " "
            if (n === "next") return qsTr("“next” is reserved")
            if (backend.profileNames.indexOf(n) >= 0) return qsTr("“%1” already exists").arg(n)
            if (n.length > 24) return qsTr("Use at most 24 characters")
            return ""
        }
        Component.onCompleted: standardButton(Dialog.Ok).enabled = Qt.binding(() => problem === "")
        onOpened: { nameField.text = ""; nameField.forceActiveFocus() }
        onAccepted: backend.createProfile(nameField.text)
        ColumnLayout {
            spacing: 8
            Text {
                text: qsTr("Starts as a copy of “%1”.").arg(backend.editProfile)
                color: theme.dim
                font.pixelSize: 12
            }
            TextField {
                id: nameField
                Layout.preferredWidth: 280
                placeholderText: qsTr("Name, e.g. gaming")
                onAccepted: if (newProfileDialog.problem === "") newProfileDialog.accept()
            }
            Text {
                text: newProfileDialog.problem.trim()
                visible: text !== ""
                color: theme.red
                font.pixelSize: 12
            }
        }
    }

    ShortcutsOverlay { id: help }

    // ---- toast
    Rectangle {
        id: toast
        property bool error: false
        function show(msg, isError) {
            toastText.text = msg
            error = isError
            opacity = 1
            hideTimer.restart()
        }
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 24
        width: Math.min(toastText.implicitWidth + 32, win.width - 40)
        height: toastText.implicitHeight + 20
        radius: theme.radius
        color: theme.surface
        border.color: error ? theme.red : theme.border
        opacity: 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 180 } }
        Text {
            id: toastText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, win.width - 72)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: toast.error ? theme.red : theme.foreground
            font.pixelSize: 13
        }
        Timer { id: hideTimer; interval: 3500; onTriggered: toast.opacity = 0 }
    }
}
