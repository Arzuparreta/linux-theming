import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: root
    required property var s
    required property bool recoveryNeeded
    required property bool problemDetails
    signal openRecoveryRequested()
    signal handleProblemRequested()
    signal toggleProblemDetailsRequested()
    signal openActivationRequested()

    spacing: 8

    Banner {
        Layout.fillWidth: true
        visible: root.recoveryNeeded
        tone: "danger"
        title: "An earlier change was interrupted"
        body: "Recover it before applying another theme. Recovery shows exactly what will be restored."
        Command { text: "Open recovery"; onClicked: root.openRecoveryRequested() }
    }
    Banner {
        objectName: "messageBanner"
        Layout.fillWidth: true
        visible: !!root.s.error || !!root.s.notice
        tone: root.s.error ? "danger" : "success"
        title: root.s.error ? root.s.problem.title || "Something needs attention" : root.s.notice
        body: root.s.error ? (root.s.problem.body || "") + (root.problemDetails ? "\n\n" + root.s.error : "") : ""
        Command { visible: !!root.s.error; compact: true; text: root.s.problem.label || "Check again"; onClicked: root.handleProblemRequested(); enabled: !root.s.busy }
        Command { visible: !!root.s.error; compact: true; quiet: true; text: root.problemDetails ? "Hide details" : "Details"; onClicked: root.toggleProblemDetailsRequested() }
        Command { visible: !root.s.error && root.s.activation.length > 0; compact: true; text: "How to see the colors…"; onClicked: root.openActivationRequested() }
    }
}
