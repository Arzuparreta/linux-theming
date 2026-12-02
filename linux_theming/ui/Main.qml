import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: window
    required property QtObject controller
    readonly property var s: controller.viewState
    readonly property var overview: controller.overview
    readonly property var imageFolder: controller.imageFolder
    readonly property int folderImageCount: themePage.imageCount
    // Quick mode: opened to change the theme. Starts on the Theme page with
    // search focused; Escape closes the window without applying anything.
    property bool dailyMode: false
    property int page: 0
    onPageChanged: {
        if (page === 1) applicationsLoader.ensure()
        if (page === 2) historyLoader.ensure()
    }
    function shown(loader) { return !!(loader.item && loader.item.visible) }
    readonly property bool canNavigate: !s.busy && s.loaded && !shown(reviewLoader) && !shown(inspectorLoader) && !shown(exportLoader) && !shown(connectionLoader) && !shown(accessLoader) && !shown(activationLoader) && !shown(shortcutsLoader) && !shown(updateLoader) && !moreMenu.visible && !(filePickersLoader.item && filePickersLoader.item.anyVisible)
    onDailyModeChanged: {
        if (dailyMode) page = 0
        if (dailyMode && canNavigate) Qt.callLater(themePage.focusSearch)
    }
    Component.onCompleted: if (dailyMode) { width = 980; Qt.callLater(themePage.focusSearch) }
    property var inspected: ({})
    property bool problemDetails: false
    readonly property string latestActive: (overview.history.filter(h => ["applied", "prepared", "recovery-needed", "undoing"].indexOf(h.status) >= 0)[0] || ({})).id || ""
    readonly property bool recoveryNeeded: overview.history.some(h => ["prepared", "recovery-needed", "undoing"].indexOf(h.status) >= 0)
    readonly property bool compactHeader: width < 900
    readonly property var addedApps: s.hasApplied ? s.profile.components.filter(id => s.applied.components.indexOf(id) < 0) : []
    readonly property var removedApps: s.hasApplied ? s.applied.components.filter(id => s.profile.components.indexOf(id) < 0) : []
    function componentName(id) { const c = overview.components.find(item => item.id === id); return c ? c.name : id }
    function themeName(t) { return t ? (t.wallpaper ? fileName(t.wallpaper) : "Default colors") + " · " + (t.polarity === "light" ? "Light" : "Dark") : "" }
    width: 1120
    height: 780
    minimumWidth: 760
    minimumHeight: 600
    visible: true
    title: "Linux Theming"
    color: Theme.window
    font.family: "sans-serif"
    font.pixelSize: Theme.body
    palette.window: Theme.window
    palette.windowText: Theme.text
    palette.text: Theme.text
    palette.base: Theme.surface
    palette.alternateBase: Theme.raised
    palette.button: Theme.raised
    palette.buttonText: Theme.text
    palette.highlight: Theme.accentBorder
    palette.highlightedText: Theme.text
    palette.toolTipBase: Theme.raised
    palette.toolTipText: Theme.text
    palette.placeholderText: Theme.textFaint
    palette.mid: Theme.borderStrong
    palette.dark: Theme.border
    palette.light: Theme.hover
    onClosing: function(close) {
        if (s.busy) { close.accepted = false; controller.explainBusyClose() }
        // Never quit halfway through replacing the AppImage; cancel or wait.
        else if (s.update.status === "working") { close.accepted = false; openUpdates() }
    }
    function openUpdates() { updateLoader.ensure(); updateLoader.item.open() }
    function openAccessDialog() { controller.refreshLauncher(); accessLoader.ensure(); accessLoader.item.open() }
    function openActivation() { activationLoader.ensure(); activationLoader.item.open() }
    function openShortcuts() { shortcutsLoader.ensure(); shortcutsLoader.item.open() }
    function openWallpaperPicker() { filePickersLoader.ensure(); filePickersLoader.item.openWallpaper(controller.navigationFolderUrl) }
    function closeWallpaperPicker() { if (filePickersLoader.item) filePickersLoader.item.closeWallpaper() }
    function openFolderPicker() { filePickersLoader.ensure(); filePickersLoader.item.openFolder(controller.navigationFolderUrl) }
    function closeFolderPicker() { if (filePickersLoader.item) filePickersLoader.item.closeFolder() }
    function openExportPicker() { filePickersLoader.ensure(); filePickersLoader.item.openExport() }
    function setDailyMode(enabled) { dailyMode = enabled }
    function fileName(path) { return path ? path.split("/").pop() : "" }
    function evidence(c) {
        return (c.installed === null ? "Availability unknown" : c.installed ? "Installed" : "Not found")
             + " · " + (c.running ? "Running" : "Not running")
             + (c.current_session ? " · Active session" : "")
             + (c.managed ? " · Uses the palette" : "")
    }
    function inspect(c) { inspected = c; inspectorLoader.ensure(); inspectorLoader.item.open() }
    function sessionName() {
        const active = overview.components.find(c => c.current_session)
        const desktop = active ? active.name : overview.session.desktop
        const type = overview.session.type
        return (desktop && desktop !== "Unknown" ? desktop : "Desktop") + (type && type !== "unknown" ? " · " + (type === "x11" ? "X11" : type.charAt(0).toUpperCase() + type.slice(1)) : "")
    }
    function handleProblem() {
        switch (s.problem.action) {
        case "image": openWallpaperPicker(); break
        case "folder": openFolderPicker(); break
        case "save": openExportPicker(); break
        case "review": controller.review(); break
        case "history": page = 2; break
        case "copy": controller.copyText(s.problem.command); break
        case "access": openAccessDialog(); break
        default: controller.refresh()
        }
    }
    function openExport(component) { exportLoader.ensure(); exportLoader.item.openAndRender(component) }

    Connections {
        target: window.controller
        function onChanged() {
            if (s.connection.id) {
                connectionLoader.ensure()
                if (!connectionLoader.item.visible) connectionLoader.item.open()
            } else if (connectionLoader.item && connectionLoader.item.visible) {
                connectionLoader.item.close()
            }
            if (s.review.kind) {
                reviewLoader.ensure()
                if (!reviewLoader.item.visible) reviewLoader.item.open()
            } else if (reviewLoader.item && reviewLoader.item.visible) {
                reviewLoader.item.close()
            }
        }
    }
    Shortcut { sequence: "Ctrl+Return"; enabled: window.canNavigate && !recoveryNeeded; onActivated: controller.review() }
    Shortcut { sequence: "Ctrl+R"; enabled: window.canNavigate && !s.scanning; onActivated: controller.refresh() }
    Shortcut { sequence: "Ctrl+F"; enabled: window.canNavigate; onActivated: { page = 0; themePage.focusSearch() } }
    // Escape clears the search, returns to the Theme page, then closes a quick theme change.
    Shortcut { sequence: "Escape"; enabled: window.canNavigate; onActivated: { if (page !== 0) page = 0; else if (!themePage.handleEscape() && dailyMode) window.close() } }
    Shortcut { sequence: "Ctrl+Shift+R"; enabled: window.canNavigate; onActivated: controller.chooseRandom() }
    Shortcut { sequence: "Alt+D"; enabled: window.canNavigate; onActivated: controller.setOption("polarity", s.profile.polarity === "dark" ? "light" : "dark") }
    Shortcut { sequence: "Alt+M"; enabled: window.canNavigate; onActivated: controller.setOption("mode", s.profile.mode === "adaptive" ? "safe" : "adaptive") }
    Shortcut { sequence: "Ctrl+Z"; enabled: window.canNavigate && !(window.activeFocusItem instanceof TextInput) && !(window.activeFocusItem instanceof TextEdit); onActivated: controller.undoLatest() }
    Shortcut { sequence: "Ctrl+1"; enabled: window.canNavigate; onActivated: page = 0 }
    Shortcut { sequence: "Ctrl+2"; enabled: window.canNavigate; onActivated: page = 1 }
    Shortcut { sequence: "Ctrl+3"; enabled: window.canNavigate; onActivated: page = 2 }
    Shortcut { sequences: ["F1", "Ctrl+?"]; enabled: window.canNavigate; onActivated: window.openShortcuts() }
    Loader {
        id: filePickersLoader
        function ensure() { if (!item) setSource(Qt.resolvedUrl("FilePickers.qml"), { controller: window.controller }) }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // Header: identity, sections, desktop status and secondary actions.
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 56
            color: Theme.window
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 14
                spacing: 6
                Image { source: "icon.svg"; sourceSize: Qt.size(26, 26); Layout.preferredWidth: 26; Layout.preferredHeight: 26; Accessible.ignored: true }
                Text {
                    visible: !window.compactHeader
                    Layout.leftMargin: 4
                    Layout.rightMargin: 18
                    text: "Linux Theming"
                    color: Theme.text
                    font.pixelSize: Theme.title
                    font.weight: Font.DemiBold
                }
                Item { visible: window.compactHeader; implicitWidth: 10 }
                Repeater {
                    model: [{ label: "Theme", icon: "palette", name: "tabTheme" },
                            { label: "Applications", icon: "apps", name: "tabApplications" },
                            { label: "History", icon: "history", name: "tabHistory" }]
                    Button {
                        id: tab
                        required property var modelData
                        required property int index
                        objectName: modelData.name
                        readonly property bool current: window.page === index
                        Layout.fillHeight: true
                        hoverEnabled: true
                        activeFocusOnTab: true
                        leftPadding: 12
                        rightPadding: 12
                        readonly property bool flagged: (index === 1 && (window.addedApps.length > 0 || window.removedApps.length > 0)) || (index === 2 && window.recoveryNeeded)
                        Accessible.role: Accessible.PageTab
                        Accessible.name: modelData.label + (flagged ? (index === 2 ? ", recovery needed" : ", changes waiting for review") : "")
                        Accessible.selected: current
                        ToolTip.visible: hovered
                        ToolTip.text: Accessible.name + " · Ctrl+" + (index + 1)
                        ToolTip.delay: 700
                        onClicked: window.page = index
                        contentItem: RowLayout {
                            spacing: 7
                            Icon { name: tab.modelData.icon; size: 16; color: tab.current ? Theme.accent : Theme.textMuted }
                            Text {
                                text: tab.modelData.label
                                color: tab.current ? Theme.text : tab.hovered ? Theme.text : Theme.textMuted
                                font.pixelSize: Theme.body
                                font.weight: tab.current ? Font.DemiBold : Font.Normal
                            }
                            Rectangle {
                                visible: tab.flagged
                                implicitWidth: 7
                                implicitHeight: 7
                                radius: 4
                                color: tab.index === 2 ? Theme.danger : Theme.warning
                            }
                        }
                        background: Item {
                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 2
                                radius: 1
                                color: tab.current ? Theme.accent : "transparent"
                            }
                            Rectangle {
                                anchors.fill: parent
                                anchors.topMargin: 10
                                anchors.bottomMargin: 10
                                radius: Theme.radiusSmall
                                color: tab.hovered && !tab.current ? Theme.raised : "transparent"
                                border.width: tab.visualFocus ? 2 : 0
                                border.color: Theme.focus
                            }
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                Chip {
                    visible: !window.compactHeader && s.loaded
                    text: sessionName()
                    tone: "neutral"
                    Accessible.name: "Current session: " + text
                }
                Command {
                    objectName: "checkDesktop"
                    quiet: true
                    iconName: "refresh"
                    text: s.scanning ? "Checking…" : ""
                    enabled: !s.busy && !s.scanning
                    hint: "Ctrl+R"
                    Accessible.name: "Check desktop again"
                    Accessible.description: "Look for applications again; your pending choices are kept"
                    onClicked: controller.refresh()
                }
                Command {
                    objectName: "updateIndicator"
                    visible: (s.update.status === "available" || s.update.status === "installed") && !window.shown(updateLoader)
                    compact: true
                    quiet: true
                    text: s.update.status !== "installed" ? "Update " + s.update.version
                        : s.update.restored ? "Restart to use " + s.update.installed : "Restart to update"
                    Accessible.description: s.update.status === "installed"
                        ? "Linux Theming " + s.update.installed + " is installed; restart to use it"
                        : "Linux Theming " + s.update.version + " is available. Review the update before anything is downloaded."
                    onClicked: window.openUpdates()
                }
                Command {
                    id: moreButton
                    objectName: "moreActions"
                    quiet: true
                    iconName: "menu-dots"
                    Accessible.name: "More actions"
                    onClicked: moreMenu.open()
                    Menu {
                        id: moreMenu
                        y: moreButton.height + 4
                        x: moreButton.width - width
                        MenuItem { text: "Export theme file…"; enabled: !s.busy && !!(s.palette || ({})).special; onTriggered: window.openExport() }
                        MenuItem { text: "Menu entry and shortcut…"; enabled: !s.busy; onTriggered: window.openAccessDialog() }
                        MenuItem { objectName: "checkForUpdates"; text: "Check for updates…"; onTriggered: window.openUpdates() }
                        MenuSeparator {}
                        MenuItem { text: "Keyboard shortcuts    F1"; onTriggered: window.openShortcuts() }
                    }
                }
            }
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: Theme.border }
        }

        // Messages that need attention appear above every page.
        Loader {
            id: bannersLoader
            readonly property bool needed: window.recoveryNeeded || !!s.error || !!s.notice
            function syncSource() {
                if (needed && !item) {
                    setSource(Qt.resolvedUrl("MessageBanners.qml"), {
                        s: window.s,
                        recoveryNeeded: window.recoveryNeeded,
                        problemDetails: window.problemDetails
                    })
                }
            }
            Layout.fillWidth: true
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.topMargin: needed ? 14 : 0
            visible: needed
            onNeededChanged: syncSource()
            Component.onCompleted: syncSource()
            onLoaded: {
                item.s = Qt.binding(function() { return window.s })
                item.recoveryNeeded = Qt.binding(function() { return window.recoveryNeeded })
                item.problemDetails = Qt.binding(function() { return window.problemDetails })
                item.openRecoveryRequested.connect(function() { window.page = 2 })
                item.handleProblemRequested.connect(window.handleProblem)
                item.toggleProblemDetailsRequested.connect(function() { window.problemDetails = !window.problemDetails })
                item.openActivationRequested.connect(window.openActivation)
            }
        }

        StackLayout {
            currentIndex: window.page
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: 20
            Layout.bottomMargin: 14

            ThemePage {
                id: themePage
                controller: window.controller
                s: window.s
                overview: window.overview
                folder: window.imageFolder
                onImageRequested: window.openWallpaperPicker()
                onFolderRequested: window.openFolderPicker()
                onApplicationsRequested: window.page = 1
                onExportRequested: window.openExport()
                onUndoRequested: if (window.latestActive && !window.recoveryNeeded && window.canNavigate) controller.undoLatest()
            }
            Loader {
                id: applicationsLoader
                function ensure() {
                    if (!item) setSource(Qt.resolvedUrl("ApplicationsPage.qml"), {
                        controller: window.controller,
                        s: window.s,
                        overview: window.overview
                    })
                }
                onLoaded: {
                    item.s = Qt.binding(function() { return window.s })
                    item.overview = Qt.binding(function() { return window.overview })
                    item.detailsRequested.connect(window.inspect)
                }
            }
            Loader {
                id: historyLoader
                function ensure() {
                    if (!item) setSource(Qt.resolvedUrl("HistoryPage.qml"), {
                        controller: window.controller,
                        latestActive: window.latestActive,
                        s: window.s,
                        overview: window.overview
                    })
                }
                onLoaded: {
                    item.latestActive = Qt.binding(function() { return window.latestActive })
                    item.s = Qt.binding(function() { return window.s })
                    item.overview = Qt.binding(function() { return window.overview })
                    item.previewRequested.connect(function(wallpaper, polarity, mode) {
                        window.controller.previewTheme(wallpaper, polarity, mode)
                        window.page = 0
                    })
                }
            }
        }

        // Status and decision bar: applied theme, preview candidate, actions.
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 68
            color: Theme.surface
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; height: 1; color: Theme.border }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                spacing: 12
                Rectangle {
                    Layout.preferredWidth: 56
                    Layout.preferredHeight: 34
                    radius: 4
                    color: Theme.canvas
                    clip: true
                    visible: !!s.profile.wallpaper || s.hasApplied
                    Image {
                        anchors.fill: parent
                        source: s.wallpaperUrl
                        sourceSize: Qt.size(112, 68)
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                    }
                    Row {
                        visible: !s.profile.wallpaper
                        anchors.centerIn: parent
                        spacing: 2
                        Repeater { model: [1, 2, 4, 5]; Rectangle { required property int modelData; width: 7; height: 14; radius: 2; color: (s.palette.colors || ({}))["color" + modelData] || Theme.hover } }
                    }
                }
                ColumnLayout {
                    objectName: "appliedReference"
                    Layout.fillWidth: true
                    spacing: 3
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            Layout.maximumWidth: implicitWidth
                            text: (s.profile.wallpaper ? fileName(s.profile.wallpaper) : "Default colors") + " · " + (s.profile.polarity === "light" ? "Light" : "Dark")
                            color: Theme.text
                            font.pixelSize: Theme.body
                            font.weight: Font.DemiBold
                            elide: Text.ElideMiddle
                            textFormat: Text.PlainText
                        }
                        Chip {
                            objectName: "draftState"
                            text: s.pending ? (s.hasApplied ? "Not applied" : "Preview") : s.hasApplied ? "Applied" : "Preview"
                            tone: s.pending ? "warning" : s.hasApplied ? "accent" : "neutral"
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: s.pending && s.hasApplied
                            ? "Applied now: " + themeName(s.applied)
                              + (window.addedApps.length ? " · adds " + window.addedApps.map(componentName).join(", ") : "")
                              + (window.removedApps.length ? " · restores " + window.removedApps.map(componentName).join(", ") : "")
                              + (s.profile.set_wallpaper && s.profile.wallpaper && s.profile.wallpaper !== s.applied.wallpaper ? " · sets wallpaper" : "")
                              + (s.profile.restore_wallpaper !== s.applied.restore_wallpaper ? (s.profile.restore_wallpaper ? " · restores at login" : " · stops login restore") : "")
                            : !s.hasApplied ? "Nothing applied by Linux Theming yet"
                            : s.profile.components.length ? "Used by " + s.profile.components.map(componentName).join(", ") : "Palette only"
                        color: Theme.textFaint
                        font.pixelSize: Theme.caption
                        elide: Text.ElideMiddle
                        textFormat: Text.PlainText
                    }
                }
                Command {
                    objectName: "discardDraft"
                    visible: s.pending && s.hasApplied
                    quiet: true
                    text: "Discard"
                    enabled: !s.busy
                    Accessible.description: "Return to the applied theme and applications"
                    onClicked: controller.discardDraft()
                }
                Command {
                    objectName: "undoLatest"
                    // Undo reverts files on disk; keep it apart from discarding a draft.
                    visible: !!window.latestActive && !window.recoveryNeeded
                    quiet: s.pending
                    iconName: "undo"
                    text: s.pending && window.width < 980 ? "Undo…" : "Undo last apply…"
                    enabled: !s.busy
                    Accessible.name: "Undo last apply"
                    Accessible.description: "Review restoring the configuration from before " + themeName(s.applied) + " was applied. Ctrl+Z"
                    ToolTip.visible: hovered
                    ToolTip.text: "Shows exactly what will be restored before anything changes · Ctrl+Z"
                    ToolTip.delay: 500
                    onClicked: controller.undoLatest()
                }
                Command {
                    objectName: "chooseApplications"
                    visible: !s.profile.components.length && window.page !== 1 && s.loaded
                    primary: !!s.profile.wallpaper
                    iconName: "apps"
                    text: "Choose applications"
                    onClicked: window.page = 1
                }
                Command {
                    objectName: "reviewChanges"
                    primary: (s.pending || !s.hasApplied) && (s.profile.components.length > 0 || window.page === 1)
                    text: s.busy ? s.activity : s.pending || !s.hasApplied ? "Review changes" : "Review again"
                    hint: s.busy ? "" : "Ctrl+Enter"
                    enabled: !s.busy && s.loaded && !recoveryNeeded
                    Accessible.description: "Prepare the exact changes for approval. Nothing is applied yet."
                    onClicked: controller.review()
                }
            }
        }
    }

    Loader {
        id: connectionLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("ConnectionDialog.qml"), {
                controller: window.controller,
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
            item.exportRequested.connect(function(component) {
                window.controller.cancelConnection()
                window.openExport(component)
            })
        }
    }

    Loader {
        id: reviewLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("ReviewDialog.qml"), {
                controller: window.controller,
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
        }
    }

    Loader {
        id: inspectorLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("InspectorDialog.qml"), {
                inspected: window.inspected,
                subtitleText: window.evidence(window.inspected),
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.inspected = Qt.binding(function() { return window.inspected })
            item.subtitleText = Qt.binding(function() { return window.evidence(window.inspected) })
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
        }
    }

    Loader {
        id: activationLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("ActivationDialog.qml"), {
                controller: window.controller,
                s: window.s,
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.s = Qt.binding(function() { return window.s })
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
        }
    }

    Loader {
        id: updateLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("UpdateDialog.qml"), {
                controller: window.controller,
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
            item.restartRequested.connect(function() { window.controller.restartAfterUpdate(window.dailyMode) })
        }
    }

    Loader {
        id: accessLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("AccessDialog.qml"), {
                controller: window.controller,
                s: window.s,
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.s = Qt.binding(function() { return window.s })
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
        }
    }

    Loader {
        id: exportLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("ExportDialog.qml"), {
                controller: window.controller,
                s: window.s,
                overview: window.overview,
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.s = Qt.binding(function() { return window.s })
            item.overview = Qt.binding(function() { return window.overview })
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
            item.saveRequested.connect(window.openExportPicker)
        }
    }

    Loader {
        id: shortcutsLoader
        function ensure() {
            if (!item) setSource(Qt.resolvedUrl("ShortcutsDialog.qml"), {
                windowWidth: window.width,
                windowHeight: window.height
            })
        }
        onLoaded: {
            item.windowWidth = Qt.binding(function() { return window.width })
            item.windowHeight = Qt.binding(function() { return window.height })
        }
    }
}
