import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Sheet {
    id: exportDialog
    objectName: "exportDialog"
    required property QtObject controller
    property var s: controller.viewState
    property var overview: controller.overview
    property real windowWidth: 1120
    property real windowHeight: 780
    signal saveRequested()

    function openAndRender(component) {
        exportDialog.open()
        if (component) {
            const items = exportFormat.model || []
            for (let i = 0; i < items.length; ++i) {
                if (items[i].id === component) {
                    exportFormat.currentIndex = i
                    break
                }
            }
            controller.renderExport(component)
        } else if (!s.exportText && exportFormat.count > 0) {
            controller.renderExport(exportFormat.model[Math.max(0, exportFormat.currentIndex)].id)
        }
    }

    width: Math.min(windowWidth - 40, 760)
    height: Math.min(windowHeight - 40, 640)
    title: "Export theme file"
    subtitle: "Save or copy a theme file for your own configuration. Exporting does not connect an application or change its settings."

    contentItem: ColumnLayout {
        spacing: 12
        Banner { Layout.fillWidth: true; visible: !!exportDialog.s.notice && exportDialog.visible; tone: "success"; title: exportDialog.s.notice }
        Banner { Layout.fillWidth: true; visible: !!exportDialog.s.error && exportDialog.visible; tone: "danger"; title: exportDialog.s.problem.title || ""; body: exportDialog.s.problem.body || "" }
        RowLayout {
            spacing: 10
            Text { text: "Format"; color: Theme.textMuted; font.pixelSize: Theme.body }
            ComboBox {
                id: exportFormat
                objectName: "exportFormat"
                Layout.preferredWidth: 260
                model: exportDialog.overview.components.filter(c => c.supported && ["gnome", "xfce"].indexOf(c.id) < 0)
                textRole: "name"
                enabled: !exportDialog.s.busy
                onActivated: exportDialog.controller.renderExport(model[currentIndex].id)
            }
            Item { Layout.fillWidth: true }
        }
        Code { Layout.fillWidth: true; Layout.fillHeight: true; text: exportDialog.s.exportText || "Choose a format to preview, copy or save." }
        RowLayout {
            Item { Layout.fillWidth: true }
            Command { text: "Close"; enabled: !exportDialog.s.busy; onClicked: exportDialog.close() }
            Command { text: "Copy"; enabled: !!exportDialog.s.exportText && !exportDialog.s.busy; onClicked: exportDialog.controller.copyText(exportDialog.s.exportText) }
            Command { text: "Save as…"; primary: true; enabled: !!exportDialog.s.exportText && !exportDialog.s.busy; onClicked: exportDialog.saveRequested() }
        }
    }
}
