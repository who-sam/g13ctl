import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Filled button in the theme accent; its label stays readable on light accents.
Button {
    id: btn
    Material.roundedScale: Material.NotRounded
    contentItem: Text {
        text: btn.text
        font.pixelSize: 13
        font.weight: Font.DemiBold
        color: btn.enabled ? theme.accentForeground : theme.dim
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        implicitHeight: 34
        implicitWidth: 90
        radius: Math.min(theme.radius, 6)
        color: !btn.enabled ? theme.border
             : btn.down ? Qt.darker(theme.accent, 1.15)
             : btn.hovered ? Qt.lighter(theme.accent, 1.08) : theme.accent
    }
}
