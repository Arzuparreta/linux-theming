import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: paletteContent
    required property QtObject controller
    property var preview: ({})
    property bool busy: false
    property bool previewing: false
    property real detailsWidth: 360
    signal exportRequested()

    spacing: 10
    GridLayout {
        Layout.fillWidth: true
        columns: 9
        columnSpacing: 4
        rowSpacing: 4
        opacity: paletteContent.previewing ? 0.55 : 1
        Behavior on opacity { NumberAnimation { duration: 120 } }
        Repeater {
            // Full names, centered over each column, overflow into the short
            // neighbouring names; very narrow cards use abbreviations.
            model: (paletteContent.detailsWidth - 102) / 8 < 36 ? ["", "blk", "red", "grn", "yel", "blu", "mag", "cyn", "wht"] : ["", "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
            Text {
                required property string modelData
                Layout.fillWidth: !!modelData
                Layout.preferredWidth: modelData ? 10 : 46
                text: modelData
                color: Theme.textFaint
                font.pixelSize: 11
                horizontalAlignment: Text.AlignHCenter
                Accessible.ignored: true
            }
        }
        Repeater {
            model: 18
            Item {
                id: cell
                required property int index
                readonly property bool label: index % 9 === 0
                readonly property int colorIndex: index < 9 ? index - 1 : index - 2
                readonly property color swatch: (paletteContent.preview.colors || ({}))["color" + colorIndex] || Theme.raised
                Layout.fillWidth: !label
                Layout.preferredWidth: label ? 46 : 10
                implicitHeight: 24
                Text {
                    visible: cell.label
                    anchors.verticalCenter: parent.verticalCenter
                    text: cell.index === 0 ? "Normal" : "Bright"
                    color: Theme.textFaint
                    font.pixelSize: Theme.caption
                }
                Rectangle {
                    visible: !cell.label
                    anchors.fill: parent
                    radius: 4
                    color: cell.swatch
                    border.width: 1
                    border.color: Qt.rgba(1, 1, 1, 0.14)
                    Accessible.role: Accessible.Graphic
                    readonly property string role: ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"][cell.colorIndex % 8] + (cell.colorIndex >= 8 ? ", bright" : "")
                    Accessible.name: "Color " + cell.colorIndex + ", " + role + ": " + cell.swatch + ". Copy"
                    property bool copied: false
                    Timer { id: copiedTimer; interval: 1200; onTriggered: parent.copied = false }
                    HoverHandler { id: swatchHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: { paletteContent.controller.copyText(cell.swatch.toString()); parent.copied = true; copiedTimer.restart() } }
                    ToolTip.visible: swatchHover.hovered || copied
                    ToolTip.text: copied ? "Copied " + cell.swatch : role.charAt(0).toUpperCase() + role.slice(1) + " (color " + cell.colorIndex + ") · " + cell.swatch
                    ToolTip.delay: 300
                }
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: "Click a color to copy its value."
            color: Theme.textFaint
            font.pixelSize: Theme.caption
            wrapMode: Text.Wrap
        }
        Command {
            objectName: "exportTheme"
            compact: true
            quiet: true
            iconName: "export"
            text: "Export file…"
            enabled: !paletteContent.busy && !!paletteContent.preview.special
            Accessible.description: "Save a theme file for your own configuration. Does not connect an application."
            onClicked: paletteContent.exportRequested()
        }
    }
}
