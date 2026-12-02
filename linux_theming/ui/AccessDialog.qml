import QtQuick
import QtQuick.Layouts

Sheet {
    id: accessDialog
    objectName: "accessDialog"
    required property QtObject controller
    property var s: controller.viewState
    property real windowWidth: 1120
    property real windowHeight: 780

    width: Math.min(660, windowWidth - 40)
    height: Math.min(windowHeight - 40, implicitHeight)
    title: "Menu entry and shortcut"
    subtitle: "Add a reversible entry to your application menu. Choose your own shortcut in your desktop's keyboard settings; no key binding is changed here."

    contentItem: ColumnLayout {
        spacing: 14
        Banner { Layout.fillWidth: true; visible: !!accessDialog.s.launcher.error; tone: "warning"; title: accessDialog.s.launcher.error || "" }
        Banner {
            Layout.fillWidth: true
            visible: !!accessDialog.s.launcher.repair_needed
            tone: "warning"
            title: "The menu entry needs repair"
            body: accessDialog.s.launcher.available
                  ? "Choose Update entry to make the menu use this copy of Linux Theming. Update any keyboard shortcut in your desktop settings using the command below."
                  : "Open this AppImage from its stable location and choose Update entry."
        }
        Command { visible: !!accessDialog.s.launcher.interrupted; text: "Recover interrupted menu change…"; onClicked: { accessDialog.close(); accessDialog.controller.recoverLauncher() } }
        Body { Layout.fillWidth: true; text: "Use this command for a keyboard shortcut. It opens Linux Theming ready to change the theme; opening it again brings the existing window forward where your desktop allows it." }
        Code { objectName: "shortcutCommand"; Layout.fillWidth: true; Layout.preferredHeight: 64; text: accessDialog.s.launcher.command || "Open the AppImage from a stable location to register a menu entry." }
        RowLayout {
            Command { objectName: "copyShortcutCommand"; text: "Copy command"; compact: true; enabled: !!accessDialog.s.launcher.command; onClicked: accessDialog.controller.copyText(accessDialog.s.launcher.command) }
            Item { Layout.fillWidth: true }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.border }
        RowLayout {
            Command { text: "Close"; onClicked: accessDialog.close() }
            Item { Layout.fillWidth: true }
            Command { objectName: "removeLauncher"; text: "Remove entry…"; danger: true; enabled: !accessDialog.s.busy && !!accessDialog.s.launcher.registered; onClicked: { accessDialog.close(); accessDialog.controller.reviewLauncher(true) } }
            Command { objectName: "registerLauncher"; text: accessDialog.s.launcher.registered ? "Update entry…" : "Add to menu…"; primary: true; enabled: !accessDialog.s.busy && !!accessDialog.s.launcher.available; onClicked: { accessDialog.close(); accessDialog.controller.reviewLauncher(false) } }
        }
    }
}
